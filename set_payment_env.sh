#!/bin/bash
# Generate the payment-gateway environment variables for Biashara Bridges.
#
# The app reads configuration from the .env file at /var/www/biashara_bridges/.env
# on the VPS (loaded via python-decouple). This script prints a ready-to-paste
# block of the payment-gateway keys with placeholder values — fill in the real
# values, append the block to that .env file, then restart the app
# (run `biashara-deploy`, or `supervisorctl restart all`).

cat <<'ENV'
# ---- Payment gateways ----
STRIPE_PUBLIC_KEY=pk_test_your_stripe_public_key_here
STRIPE_SECRET_KEY=sk_test_your_stripe_secret_key_here
STRIPE_WEBHOOK_SECRET=whsec_your_webhook_secret_here
PAYPAL_CLIENT_ID=your_paypal_client_id_here
PAYPAL_CLIENT_SECRET=your_paypal_client_secret_here
PAYPAL_MODE=sandbox
MPESA_CONSUMER_KEY=your_mpesa_consumer_key_here
MPESA_CONSUMER_SECRET=your_mpesa_consumer_secret_here
MPESA_BUSINESS_SHORTCODE=174379
MPESA_PASSKEY=your_mpesa_passkey_here
MPESA_CALLBACK_URL=https://biasharabridges.com/webhooks/mpesa/
MPESA_INITIATOR_NAME=your_initiator_name
MPESA_SECURITY_CREDENTIAL=your_security_credential
CASHAPP_APP_ID=your_cashapp_app_id_here
CASHAPP_CLIENT_ID=your_cashapp_client_id_here
CASHAPP_CLIENT_SECRET=your_cashapp_client_secret_here
CASHAPP_ACCESS_TOKEN=your_cashapp_access_token_here
CASHAPP_LOCATION_ID=your_cashapp_location_id_here
VENMO_MERCHANT_ID=your_venmo_merchant_id_here
VENMO_PUBLIC_KEY=your_venmo_public_key_here
VENMO_PRIVATE_KEY=your_venmo_private_key_here
PAYMENT_ENCRYPTION_KEY=your_fernet_encryption_key_here
ENABLE_STRIPE=True
ENABLE_PAYPAL=True
ENABLE_MPESA=True
ENABLE_CASHAPP=True
ENABLE_VENMO=True
ENABLE_WALLET_PAYMENTS=True
ENV

echo "" >&2
echo "Append the block above to /var/www/biashara_bridges/.env (fill in real values)," >&2
echo "then restart the app: biashara-deploy" >&2
