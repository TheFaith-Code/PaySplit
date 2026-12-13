# curl walkthrough (amounts are kobo; percent is basis points)
```bash
API=http://localhost:8000/v1
TOKEN=$(curl -s $API/auth/signup -H 'content-type: application/json' \
  -d '{"email":"ada@example.com","password":"password123","full_name":"Ada"}' | jq -r .access_token)
H="Authorization: Bearer $TOKEN"; J='content-type: application/json'

# Mock KYC needs any valid Base64 image. With KYC_PROVIDER=dojah, use a real selfie photo.
SELFIE="data:image/jpeg;base64,$(python -c "import base64;print(base64.b64encode(b'demo selfie placeholder').decode())")"
curl -s -X POST $API/verification/kyc -H "$H" -H "$J" -d "{\"bvn\":\"12345678901\",\"selfie_image\":\"$SELFIE\"}"

MOM=$(curl -s $API/recipients -H "$H" -H "$J" -d '{"label":"Mother","kind":"external","bank_code":"058","account_number":"0123456789"}' | jq -r .id)
SAV=$(curl -s $API/recipients -H "$H" -H "$J" -d '{"label":"Savings","kind":"savings"}' | jq -r .id)

curl -s $API/rules -H "$H" -H "$J" -d "{\"recipient_id\":\"$MOM\",\"kind\":\"fixed\",\"value\":10000000,\"priority\":1}"
curl -s $API/rules -H "$H" -H "$J" -d "{\"recipient_id\":\"$SAV\",\"kind\":\"percent\",\"value\":1000,\"priority\":2}"

INC=$(curl -s $API/income -H "$H" -H "$J" -d '{"amount":60000000,"pay_day":25}' | jq -r .id)
curl -s $API/rules/preview -H "$H" -H "$J" -d '{"amount":60000000}'
curl -s $API/cycles/run-now -H "$H" -H "$J" -d "{\"income_id\":\"$INC\"}"
curl -s $API/ledger/balances -H "$H"
```
