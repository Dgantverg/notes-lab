#!/bin/bash

set -euo pipefail

if ! awslocal s3api head-bucket --bucket notes-images >/dev/null 2>&1; then
  awslocal s3 mb s3://notes-images
fi

awslocal s3api put-bucket-cors \
  --bucket notes-images \
  --cors-configuration '{"CORSRules":[{"AllowedOrigins":["http://localhost:3000"],"AllowedMethods":["PUT","GET","HEAD"],"AllowedHeaders":["*"],"ExposeHeaders":["ETag"]}]}'

if ! awslocal dynamodb describe-table --table-name notes >/dev/null 2>&1; then
  awslocal dynamodb create-table \
    --table-name notes \
    --attribute-definitions \
      AttributeName=id,AttributeType=S \
      AttributeName=userId,AttributeType=S \
      AttributeName=createdAt,AttributeType=S \
    --key-schema AttributeName=id,KeyType=HASH \
    --global-secondary-indexes '[{"IndexName":"userId-createdAt-index","KeySchema":[{"AttributeName":"userId","KeyType":"HASH"},{"AttributeName":"createdAt","KeyType":"RANGE"}],"Projection":{"ProjectionType":"ALL"}}]' \
    --billing-mode PAY_PER_REQUEST
fi

if ! awslocal dynamodb describe-table --table-name users >/dev/null 2>&1; then
  awslocal dynamodb create-table \
    --table-name users \
    --attribute-definitions AttributeName=email,AttributeType=S \
    --key-schema AttributeName=email,KeyType=HASH \
    --billing-mode PAY_PER_REQUEST
fi

echo "notes-lab resources created"
