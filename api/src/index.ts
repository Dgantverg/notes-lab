import { createApp } from "./app.js";
import { DynamoNoteStore, DynamoProfileStore, DynamoUserStore, S3ImageStorage } from "./aws.js";
import { config } from "./config.js";

const start = async () => {
  const app = await createApp({
    notes: new DynamoNoteStore(),
    images: new S3ImageStorage(),
    users: new DynamoUserStore(),
    profiles: new DynamoProfileStore(),
    corsOrigin: config.corsOrigin,
    jwtSecret: config.jwtSecret,
    trustProxyHops: config.trustProxyHops,
  });
  await app.listen(config.port);
  console.log(`API listening on http://localhost:${config.port}`);
};

await start();
