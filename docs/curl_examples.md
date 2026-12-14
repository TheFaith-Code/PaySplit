# curl walkthrough (amounts are kobo; percent is basis points)
Requires `jq`. Replace `API` with your live URL (for example `https://paysplit-api.onrender.com/v1`).
```bash
API=http://localhost:8000/v1
TOKEN=$(curl -s $API/auth/signup -H 'content-type: application/json' \
  -d '{"email":"ada@example.com","password":"password123","full_name":"Ada"}' | jq -r .access_token)
A="Authorization: Bearer $TOKEN"; J='content-type: application/json'

# 1) KYC. Mock KYC accepts any valid Base64 image. With Dojah, send a real selfie.
SELFIE="data:image/jpeg;base64,$(python -c "import base64;print(base64.b64encode(b'demo selfie placeholder').decode())")"
curl -s -X POST $API/verification/kyc -H "$A" -H "$J" \
  -d "{\"bvn\":\"12345678901\",\"selfie_image\":\"$SELFIE\"}"

# 2) Beneficiary and savings wallet.
MOM=$(curl -s $API/recipients -H "$A" -H "$J" \
  -d '{"label":"Mother","kind":"external","bank_code":"058","account_number":"0123456789"}' | jq -r .id)
SAV=$(curl -s $API/wallets -H "$A" -H "$J" -d '{"label":"Savings"}' | jq -r .id)

# 3) Rules: NGN 100,000 fixed, then 10% to savings.
curl -s $API/rules -H "$A" -H "$J" \
  -d "{\"recipient_id\":\"$MOM\",\"kind\":\"fixed\",\"value\":10000000,\"priority\":1}"
curl -s $API/rules -H "$A" -H "$J" \
  -d "{\"recipient_id\":\"$SAV\",\"kind\":\"percent\",\"value\":1000,\"priority\":2}"

# 4) Income + dedicated collection account.
INC=$(curl -s $API/income -H "$A" -H "$J" -d '{"amount":60000000,"pay_day":25}' | jq -r .id)
curl -s $API/income/collection-account -H "$A"
curl -s $API/rules/preview -H "$A" -H "$J" -d '{"amount":60000000}'

# 5) Sandbox pay-in triggers the split. Use the Paystack charge.success webhook in production.
curl -s $API/income/pay-in -H "$A" -H "$J" -d '{"amount":60000000}'

# 6) Records.
curl -s $API/cycles -H "$A"
RUN=$(curl -s $API/cycles -H "$A" | jq -r '.[0].id')
curl -s $API/cycles/$RUN/receipt -H "$A"
curl -s $API/ledger/balances -H "$A"
curl -s $API/ledger/summary -H "$A"
curl -s "$API/ledger/statement?format=json" -H "$A"
curl -s "$API/ledger/statement?format=csv" -H "$A" -o statement.csv
curl -s $API/notifications -H "$A"

# 7) Manual run and session controls.
curl -s -X POST $API/cycles/run-now -H "$A" -H "$J" -d "{\"income_id\":\"$INC\"}"
curl -s $API/auth/sessions -H "$A"
curl -s -X POST $API/auth/logout -H "$A"

# 8) Password reset (dev_token appears outside production; email is the real path).
RESET=$(curl -s $API/auth/password-reset/request -H "$J" -d '{"email":"ada@example.com"}' | jq -r .dev_token)
curl -s $API/auth/password-reset/confirm -H "$J" \
  -d "{\"token\":\"$RESET\",\"new_password\":\"newpassword123\"}"
```
