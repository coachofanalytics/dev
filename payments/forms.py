from decimal import Decimal

from django import forms
from django.conf import settings

from accounts.shared_email import STAFF, account_type, account_type_name, accounts_with_email

PESAPAL_LABEL = "Sayari Pesapal (M-Pesa, Airtel Money, Visa/Mastercard)"


class DepositForm(forms.Form):
    """Form for initiating a wallet deposit"""

    amount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal(str(settings.MINIMUM_DEPOSIT_AMOUNT)),
        max_value=Decimal(str(settings.MAXIMUM_DEPOSIT_AMOUNT)),
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "placeholder": f"Min: {settings.MINIMUM_DEPOSIT_AMOUNT}, Max: {settings.MAXIMUM_DEPOSIT_AMOUNT}",
                "step": "0.01",
            }
        ),
        label="Deposit Amount (USD)",
    )

    payment_gateway = forms.ChoiceField(
        choices=[
            ("pesapal", PESAPAL_LABEL),
            ("stripe", "Credit/Debit Card (Stripe)"),
            ("paypal", "PayPal"),
            ("mpesa", "M-Pesa (Kenya)"),
            ("cashapp", "CashApp"),
            ("venmo", "Venmo"),
        ],
        widget=forms.RadioSelect(attrs={"class": "form-check-input"}),
        label="Payment Method",
    )

    terms_accepted = forms.BooleanField(
        error_messages={"required": "Please accept the terms and conditions."}
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Filter payment gateways based on settings
        available_choices = []
        if settings.ENABLE_PESAPAL:
            available_choices.append(("pesapal", PESAPAL_LABEL))
        if settings.ENABLE_STRIPE:
            available_choices.append(("stripe", "Credit/Debit Card (Stripe)"))
        if settings.ENABLE_PAYPAL:
            available_choices.append(("paypal", "PayPal"))
        if settings.ENABLE_MPESA:
            available_choices.append(("mpesa", "M-Pesa (Kenya)"))
        if settings.ENABLE_CASHAPP:
            available_choices.append(("cashapp", "CashApp"))
        if settings.ENABLE_VENMO:
            available_choices.append(("venmo", "Venmo"))

        self.fields["payment_gateway"].choices = available_choices


class MPesaDepositForm(forms.Form):
    """Additional form for M-Pesa phone number"""

    phone_number = forms.CharField(
        max_length=15,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "254712345678 or 0712345678",
            }
        ),
        label="M-Pesa Phone Number",
        help_text="Enter your Safaricom phone number (Kenyan format)",
    )

    def clean_phone_number(self):
        phone = self.cleaned_data.get("phone_number", "").strip()
        # Remove any spaces or dashes
        phone = phone.replace(" ", "").replace("-", "")

        # Ensure it starts with 254 or 0
        if not phone.startswith("254") and not phone.startswith("0"):
            raise forms.ValidationError("Phone number must start with 254 or 0")

        return phone


class StripePaymentMethodForm(forms.Form):
    """Form for Stripe payment method ID (from frontend Stripe.js)"""

    payment_method_id = forms.CharField(
        widget=forms.HiddenInput(),
        required=True,
    )


class SubscriptionPaymentForm(forms.Form):
    """Form for selecting payment method for subscription purchase"""

    payment_method = forms.ChoiceField(
        choices=[
            ("wallet", "Pay from Wallet Balance"),
            ("pesapal", PESAPAL_LABEL),
            ("stripe", "Credit/Debit Card (Stripe)"),
            ("paypal", "PayPal"),
            ("mpesa", "M-Pesa (Kenya)"),
        ],
        widget=forms.RadioSelect(attrs={"class": "form-check-input"}),
        label="Payment Method",
    )

    def __init__(self, *args, wallet_balance=None, plan_price=None, **kwargs):
        super().__init__(*args, **kwargs)
        available_choices = []

        # Only show wallet option if user has sufficient balance for the plan
        if wallet_balance and plan_price and wallet_balance >= plan_price:
            available_choices.append(("wallet", f"Pay from Wallet Balance (${wallet_balance})"))
        elif wallet_balance and wallet_balance > 0:
            # Show wallet option but with insufficient balance message
            pass  # Don't add wallet option if insufficient

        # Add other payment gateways based on settings
        if settings.ENABLE_PESAPAL:
            available_choices.append(("pesapal", PESAPAL_LABEL))
        if settings.ENABLE_STRIPE:
            available_choices.append(("stripe", "Credit/Debit Card (Stripe)"))
        if settings.ENABLE_PAYPAL:
            available_choices.append(("paypal", "PayPal"))
        if settings.ENABLE_MPESA:
            available_choices.append(("mpesa", "M-Pesa (Kenya)"))

        self.fields["payment_method"].choices = available_choices

        # Set help text if wallet has insufficient balance
        if wallet_balance and plan_price and wallet_balance < plan_price:
            self.fields["payment_method"].help_text = (
                f"Your wallet balance (${wallet_balance}) is insufficient. Please use another payment method or deposit funds first."
            )


class WalletTransferForm(forms.Form):
    """Form for transferring money between wallets"""

    recipient_email = forms.EmailField(
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "placeholder": "Enter recipient email address",
            }
        ),
        label="Recipient Email",
    )
    # Shown only when the address has accounts of several types
    recipient_type = forms.CharField(
        required=False, widget=forms.HiddenInput(), label="Pay this account"
    )
    amount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("1.00"),
        widget=forms.NumberInput(
            attrs={
                "class": "form-control",
                "placeholder": "Amount to send",
                "step": "0.01",
            }
        ),
        label="Amount to Send (USD)",
    )
    note = forms.CharField(
        required=False,
        widget=forms.Textarea(
            attrs={
                "class": "form-control",
                "placeholder": "Optional note for the recipient",
                "rows": 3,
            }
        ),
        label="Note",
    )

    def __init__(self, sender, *args, **kwargs):
        self.sender = sender
        super().__init__(*args, **kwargs)

    def clean_recipient_email(self):
        email = self.cleaned_data["recipient_email"]
        recipients = [
            user
            for user in accounts_with_email(email, exclude=self.sender)
            if user.is_active and account_type(user) != STAFF
        ]
        if not recipients:
            if email.lower() == self.sender.email.lower():
                raise forms.ValidationError("You cannot transfer money to yourself.")
            raise forms.ValidationError("Recipient user with this email does not exist.")
        if len(recipients) == 1:
            self.recipient = recipients[0]
            return self.recipient.email

        # One person, several account types: the sender says which one to pay
        field = self.fields["recipient_type"]
        options = {account_type(user) or "member": user for user in recipients}
        field.widget = forms.Select(
            attrs={"class": "form-select"},
            choices=[("", "Choose an account")]
            + [(kind, f"{account_type_name(user)} account") for kind, user in options.items()],
        )
        self.recipient = options.get(self.data.get("recipient_type"))
        if self.recipient is None:
            raise forms.ValidationError(
                "This email address has more than one account. Choose below which one to pay."
            )
        return self.recipient.email

    def clean_recipient_type(self):
        return ""  # used in clean_recipient_email

    def clean_amount(self):
        amount = self.cleaned_data.get("amount")
        wallet = getattr(self.sender, "wallet", None)
        if not wallet or wallet.balance < amount:
            raise forms.ValidationError("Insufficient balance in your wallet.")
        return amount


class OTPVerificationForm(forms.Form):
    """Form for entering the OTP code sent via email"""

    otp_code = forms.CharField(
        max_length=6,
        min_length=6,
        widget=forms.TextInput(
            attrs={
                "class": "form-control text-center",
                "placeholder": "Enter 6-digit code",
                "style": "font-size: 24px; letter-spacing: 10px; font-weight: bold;",
                "autocomplete": "one-time-code",
            }
        ),
        label="Verification Code",
    )
