from django.urls import path, include
from .login import login_csrf_token
from .password_reset import (
    ConfirmPasswordReset, PasswordResetFinished, PasswordResetSent, RequestPasswordReset,
)
from .views import (
    login_view,
    logout_view,
    register_view,
    logout_url_view,
    profile_view,
    profile_field_update,
    change_password_view,
    pending_approvals_view,
    approve_user,
    reject_user,
)

urlpatterns = [
    path('login', login_view, name='login'),
    path('login/csrf/', login_csrf_token, name='login_csrf_token'),
    path('forgot-password/', RequestPasswordReset.as_view(), name='password_reset'),
    path('forgot-password/sent/', PasswordResetSent.as_view(), name='password_reset_done'),
    path('reset-password/<uidb64>/<token>/', ConfirmPasswordReset.as_view(), name='password_reset_confirm'),
    path('reset-password/done/', PasswordResetFinished.as_view(), name='password_reset_complete'),
    path('logout', logout_view, name='logout'),
    path('logout_url_view', logout_url_view, name='logout_url_view'),
    path('register', register_view, name='register'),
    path('profile', profile_view, name='profile_view'),
    path('profile/field/', profile_field_update, name='profile_field_update'),
    path('profile/change-password/', change_password_view, name='change_password'),
    path('pending-approvals/', pending_approvals_view, name='pending_approvals'),
    path('approve-user/<int:user_id>/', approve_user, name='approve_user'),
    path('reject-user/<int:user_id>/', reject_user, name='reject_user'),
]
