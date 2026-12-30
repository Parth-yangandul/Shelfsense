# 🛒 ShelfSense

A food inventory tracker: add groceries with expiry dates and get an email before they go off.

Live app: https://shelfsense-web-blue.vercel.app

## Features

- Sign up and sign in
- Share one kitchen with your household using a one-time invite code
- Add items, then mark them used or wasted; 30-day waste report
- Shopping list
- Recipe ideas from the food expiring soonest
- Daily email at 8:30 AM IST to every household member for items expiring today, tomorrow or in 3 days
- `GET /health` (no sign-in) reports status and the deployed version

## Built with

| Tech | Purpose |
| --- | --- |
| HTML and JavaScript on Vercel | Web app |
| Amazon Cognito | Sign-in |
| API Gateway (HTTP API) | API, checks the sign-in token and limits request rate |
| AWS Lambda (Python 3.12) | Items API, recipes and daily expiry job |
| Amazon DynamoDB | Storage |
| Groq | Recipe generation |
| SSM Parameter Store | Groq API key |
| Amazon SES | Alert emails |
| Amazon EventBridge | Daily schedule |
| Terraform | Infrastructure |
| GitHub Actions | Tests and deploys |

## Layout

```
api/        Lambda code (items.py, recipes.py, expiry.py)
web/        Web app
terraform/  Infrastructure (bootstrap/ holds state and the deploy role)
scripts/    Lambda package build
tests/      Unit tests
```

## Deploy

Merging to `main` runs the tests and deploys the AWS resources. Vercel deploys `web/`.

To set up a new account:

1. Sign in to AWS (`aws login`).
2. Apply `terraform/bootstrap`, then add the repository secrets `DEPLOY_ROLE_ARN`, `STATE_BUCKET`,
   `RELEASES_BUCKET` and `SENDER_EMAIL`.
3. Store your Groq key in SSM Parameter Store as a SecureString named `/shelfsense/groq_api_key`.
4. Set the `web_origin` variable and `web/config.js` to your own addresses.
5. Click the verification link SES emails to the sender address. While your SES account is in the
   sandbox, alerts reach only verified addresses.

## Run the web app locally

```bash
python -m http.server 8000 --directory web
```

## Test

```bash
uv run --with pytest --with boto3 python -m pytest -q
```

## Author

[Parth Yangandul](https://github.com/Parth-yangandul) · MIT License
