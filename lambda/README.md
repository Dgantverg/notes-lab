# Thumbnail Lambda

The TypeScript handler reads newly uploaded objects under `images/`, creates a 320px JPEG thumbnail with `sharp`, and writes it under `thumbnails/`. The deployment script configures the S3 notification with a `prefix` filter for `images/`; because output keys use `thumbnails/`, the Lambda cannot trigger itself.

With LocalStack running:

```bash
./lambda/deploy-local.sh
```

The script builds the handler, packages its production dependencies, creates the local Lambda, and configures the `notes-images` bucket notification. In AWS, deploy the same package with an execution role granting `s3:GetObject` on `images/*` and `s3:PutObject` on `thumbnails/*`, then apply the equivalent notification configuration.
