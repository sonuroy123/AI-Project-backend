import json
import traceback
from django.http import StreamingHttpResponse
from rest_framework import status, generics
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from django.contrib.auth.models import User

from .models import Conversation, Message
from .serializers import (
    RegisterSerializer, UserSerializer,
    ConversationSerializer, ConversationListSerializer, MessageSerializer,
)
from .schema import get_schema, schema_to_prompt_text
from .llm import generate_sql, stream_answer, parse_chart_data
from .sql_executor import execute_select, validate_sql


# ---- AUTH ----

@api_view(['POST'])
@permission_classes([AllowAny])
def register(request):
    serializer = RegisterSerializer(data=request.data)
    if serializer.is_valid():
        serializer.save()
        return Response({'detail': 'Registration successful'}, status=status.HTTP_201_CREATED)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def me(request):
    serializer = UserSerializer(request.user)
    return Response(serializer.data)


# ---- CONVERSATIONS ----

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def conversations(request):
    if request.method == 'GET':
        convs = Conversation.objects.filter(user=request.user)
        serializer = ConversationListSerializer(convs, many=True)
        return Response(serializer.data)

    # POST - create new conversation
    conv = Conversation.objects.create(
        user=request.user,
        title=request.data.get('title', 'New Chat'),
    )
    serializer = ConversationSerializer(conv)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(['GET', 'DELETE'])
@permission_classes([IsAuthenticated])
def conversation_detail(request, conv_id):
    try:
        conv = Conversation.objects.get(id=conv_id, user=request.user)
    except Conversation.DoesNotExist:
        return Response({'detail': 'Not found'}, status=status.HTTP_404_NOT_FOUND)

    if request.method == 'GET':
        serializer = ConversationSerializer(conv)
        return Response(serializer.data)

    # DELETE
    conv.delete()
    return Response(status=status.HTTP_204_NO_CONTENT)


# ---- SCHEMA ----

@api_view(['GET'])
@permission_classes([IsAuthenticated])
def schema_view(request):
    refresh = request.query_params.get('refresh', 'false').lower() == 'true'
    schema = get_schema(force_refresh=refresh)
    return Response({'schema': schema})


# ---- CHAT STREAM ----

@api_view(['POST'])
@permission_classes([IsAuthenticated])
def chat_stream(request):
    """
    Main chat endpoint with streaming.
    1. Get/create conversation
    2. Fetch schema (cached)
    3. Send user question + schema to LLM -> get SQL
    4. Validate and execute SQL (SELECT only)
    5. Send results to LLM -> stream natural language answer
    6. Save messages to DB
    """
    user_message = request.data.get('message', '').strip()
    conversation_id = request.data.get('conversation_id')

    if not user_message:
        return Response({'detail': 'Message is required'}, status=status.HTTP_400_BAD_REQUEST)

    # Get or create conversation
    if conversation_id:
        try:
            conv = Conversation.objects.get(id=conversation_id, user=request.user)
        except Conversation.DoesNotExist:
            return Response({'detail': 'Conversation not found'}, status=status.HTTP_404_NOT_FOUND)
    else:
        title = user_message[:50] + ('...' if len(user_message) > 50 else '')
        conv = Conversation.objects.create(user=request.user, title=title)

    # Save user message
    Message.objects.create(conversation=conv, role='user', content=user_message)

    # Update conversation title if first message
    if conv.messages.count() == 1:
        conv.title = user_message[:50] + ('...' if len(user_message) > 50 else '')
        conv.save(update_fields=['title'])

    # Get chat history (last 3-4 messages for context)
    recent_messages = list(
        conv.messages.order_by('-created_at')[:6]
    )
    recent_messages.reverse()
    chat_history = [{'role': m.role, 'content': m.content} for m in recent_messages]

    def event_stream():
        full_response = ""
        sql_query = None
        query_result = None
        chart_data = None

        try:
            # Step 1: Get schema
            schema_text = schema_to_prompt_text()

            # Step 2: Generate SQL
            yield f"data: {json.dumps({'type': 'status', 'content': 'Generating query...'})}\n\n"

            sql_query = generate_sql(schema_text, user_message, chat_history)

            # Step 3: Validate SQL
            is_valid, error = validate_sql(sql_query)
            if not is_valid:
                yield f"data: {json.dumps({'type': 'content', 'content': error})}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'sql': None, 'chart': None, 'conversation_id': conv.id})}\n\n"
                Message.objects.create(conversation=conv, role='assistant', content=error)
                return

            # Send SQL to frontend
            yield f"data: {json.dumps({'type': 'sql', 'content': sql_query})}\n\n"
            yield f"data: {json.dumps({'type': 'status', 'content': 'Executing query...'})}\n\n"

            # Step 4: Execute SQL
            try:
                query_result, columns = execute_select(sql_query)
            except Exception as e:
                error_msg = f"Query execution error: {str(e)}"
                yield f"data: {json.dumps({'type': 'content', 'content': error_msg})}\n\n"
                yield f"data: {json.dumps({'type': 'done', 'sql': sql_query, 'chart': None, 'conversation_id': conv.id})}\n\n"
                Message.objects.create(
                    conversation=conv, role='assistant',
                    content=error_msg, sql_query=sql_query,
                )
                return

            yield f"data: {json.dumps({'type': 'status', 'content': 'Generating answer...'})}\n\n"

            # Step 5: Stream answer from LLM
            for token in stream_answer(user_message, sql_query, query_result, chat_history):
                full_response += token
                yield f"data: {json.dumps({'type': 'content', 'content': token})}\n\n"

            # Step 6: Parse chart data from response
            clean_response, chart_data = parse_chart_data(full_response)
            if chart_data:
                full_response = clean_response

            # Step 7: Send done signal with metadata
            yield f"data: {json.dumps({'type': 'done', 'sql': sql_query, 'chart': chart_data, 'query_result': query_result[:20], 'conversation_id': conv.id})}\n\n"

            # Save assistant message
            Message.objects.create(
                conversation=conv,
                role='assistant',
                content=full_response or clean_response,
                sql_query=sql_query,
                query_result=query_result[:50] if query_result else None,
                has_chart=chart_data is not None,
                chart_data=chart_data,
            )

        except Exception as e:
            error_msg = f"Error: {str(e)}"
            yield f"data: {json.dumps({'type': 'content', 'content': error_msg})}\n\n"
            yield f"data: {json.dumps({'type': 'done', 'sql': sql_query, 'chart': None, 'conversation_id': conv.id})}\n\n"
            Message.objects.create(
                conversation=conv, role='assistant',
                content=full_response + "\n\n" + error_msg if full_response else error_msg,
                sql_query=sql_query,
            )

    response = StreamingHttpResponse(event_stream(), content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    response['X-Accel-Buffering'] = 'no'
    return response
