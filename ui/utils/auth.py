import os

import boto3
from botocore import UNSIGNED
from botocore.config import Config

# public Cognito calls: no AWS credentials needed
cognito = boto3.client("cognito-idp", region_name="ap-south-1", config=Config(signature_version=UNSIGNED))


def sign_up(email, password):
    cognito.sign_up(ClientId=os.environ["COGNITO_CLIENT_ID"], Username=email, Password=password)


def confirm(email, code):
    cognito.confirm_sign_up(ClientId=os.environ["COGNITO_CLIENT_ID"], Username=email, ConfirmationCode=code)


def sign_in(email, password):
    res = cognito.initiate_auth(
        ClientId=os.environ["COGNITO_CLIENT_ID"],
        AuthFlow="USER_PASSWORD_AUTH",
        AuthParameters={"USERNAME": email, "PASSWORD": password},
    )
    return res["AuthenticationResult"]["IdToken"]
