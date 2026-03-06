from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from . import views

urlpatterns = [
    # Auth
    path('token/', TokenObtainPairView.as_view(), name='token_obtain'),
    path('token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('register/', views.register, name='register'),
    path('me/', views.me, name='me'),

    # Conversations
    path('conversations/', views.conversations, name='conversations'),
    path('conversations/<int:conv_id>/', views.conversation_detail, name='conversation_detail'),

    # Schema
    path('schema/', views.schema_view, name='schema'),

    # Chat
    path('chat/stream/', views.chat_stream, name='chat_stream'),
]
