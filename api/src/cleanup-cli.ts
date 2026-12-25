import { AwsCleanupStorage } from "./aws.js";
import { parseCleanupArgs, runCleanup } from "./cleanup.js";
import { config } from "./config.js";

try {
  const options = parseCleanupArgs(process.argv.slice(2));
  console.log(`Bucket ${config.bucketName}, table ${config.tableName}, ${config.awsEndpoint ? "local endpoint" : "real AWS"}`);
  if (!(await runCleanup(new AwsCleanupStorage(), options))) process.exitCode = 1;
} catch (error) {
  console.error(error instanceof Error ? error.message : "Cleanup failed");
  process.exitCode = 1;
}
