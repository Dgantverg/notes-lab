#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
FUNCTION_NAME="notes-thumbnail"
BUCKET_NAME="${BUCKET_NAME:-notes-images}"
ROLE_ARN="arn:aws:iam::000000000000:role/notes-thumbnail-role"
PACKAGE_DIR="$ROOT_DIR/lambda/.package"
ZIP_FILE="$ROOT_DIR/lambda/function.zip"

cd "$ROOT_DIR/lambda"
npm ci
npm run build
rm -rf "$PACKAGE_DIR"
mkdir -p "$PACKAGE_DIR"
cp -r dist/* "$PACKAGE_DIR/"
cp package.json package-lock.json "$PACKAGE_DIR/"
(cd "$PACKAGE_DIR" && npm ci --omit=dev)
(cd "$PACKAGE_DIR" && zip -qr "$ZIP_FILE" .)

awslocal iam create-role \
  --role-name notes-thumbnail-role \
  --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null 2>&1 || true
awslocal lambda delete-function --function-name "$FUNCTION_NAME" >/dev/null 2>&1 || true
awslocal lambda create-function \
  --function-name "$FUNCTION_NAME" \
  --runtime nodejs20.x \
  --handler handler.handler \
  --role "$ROLE_ARN" \
  --zip-file "fileb://$ZIP_FILE" \
  --environment "Variables={AWS_ENDPOINT_URL=http://localstack:4566}" >/dev/null

awslocal s3api put-bucket-notification-configuration \
  --bucket "$BUCKET_NAME" \
  --notification-configuration '{"LambdaFunctionConfigurations":[{"LambdaFunctionArn":"arn:aws:lambda:us-east-1:000000000000:function:'"$FUNCTION_NAME"'","Events":["s3:ObjectCreated:*"] ,"Filter":{"Key":{"FilterRules":[{"Name":"prefix","Value":"images/"}]}}}]}'

echo "S3 thumbnail trigger configured for $BUCKET_NAME/images/"
