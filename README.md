# 🛒 ShelfSense

A food inventory tracker: add groceries with expiry dates and get an email before they go off.

## Features

- Sign up and sign in; each user sees only their own items
- Add, edit and delete items
- Fresh, expiring soon and expired status, plus a chart by expiry date
- Daily email at 8:30 AM IST for items expiring today, tomorrow or in 3 days
- `GET /health` (no sign-in) reports status and the deployed version

Recipe suggestions are coming back in a later phase.

## Built with

| Tech | Purpose |
| --- | --- |
| Streamlit | UI |
| Amazon Cognito | Sign-in |
| API Gateway (HTTP API) | API, checks the sign-in token and limits request rate |
| AWS Lambda (Python 3.12) | Items API and daily expiry job |
| Amazon DynamoDB | Item storage |
| Amazon SES | Alert emails |
| Amazon EventBridge | Daily schedule |
| Terraform | Infrastructure |

## Layout

```
api/        Lambda code (items.py, expiry.py)
terraform/  Infrastructure
ui/         Streamlit app
tests/      Unit tests
```

## Deploy

1. Sign in to AWS (`aws login`).
2. Create `terraform/terraform.tfvars` with `sender_email = "you@example.com"`.
3. Run:

   ```bash
   python scripts/build.py
   cd terraform
   terraform init
   terraform apply
   ```

4. Click the verification link SES emails to the sender address. While your SES account is in the
   sandbox, alerts reach only verified addresses.

If Terraform cannot find your `aws login` credentials, run
`eval "$(aws configure export-credentials --format env)"` first.

## Run the UI

Create `ui/.env` from the Terraform outputs:

```env
API_BASE_URL=<terraform output -raw api_url>
COGNITO_CLIENT_ID=<terraform output -raw client_id>
```

```bash
pip install -r ui/requirements.txt
streamlit run ui/app.py
```

## Test

```bash
uv run --with pytest --with boto3 python -m pytest -q
```

## Author

[Parth Yangandul](https://github.com/Parth-yangandul) · MIT License
