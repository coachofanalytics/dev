
from django.urls import path, include
from . import views

app_name = 'accounts'

urlpatterns = [

    # ================= USERS VIEWS =================

    path('', views.home, name='home'),
    path('join/', views.join, name='join'),
    path('login/', views.login_view, name='account-login'),
    path('profile/', views.profile, name='account-profile'),
    path('application/', include('application.urls')),

    # ============== PAYMENT INFORMATION VIEWS ==============

    # List View
    path(
        "payment-information/",
        views.payment_information_list,
        name="payment_information_list",
    ),

    # Create View
    path(
    "payment-information/create/",
    views.PaymentInformationCreateView.as_view(),
    name="payment_information_create",
),


    path("payment-information/<int:pk>/update/",
    views.PaymentInformationUpdateView.as_view(),
    name="payment_information_update",
),

    
]
