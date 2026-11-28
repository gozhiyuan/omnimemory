"""Create the private originals bucket after the object service becomes ready."""

import os
import time

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError


def main() -> None:
    client = boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT_URL"],
        aws_access_key_id=os.environ["S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["S3_SECRET_ACCESS_KEY"],
        region_name=os.environ.get("S3_REGION", "us-east-1"),
        config=Config(connect_timeout=2, read_timeout=3, retries={"total_max_attempts": 1}),
    )
    bucket = os.environ["BUCKET_ORIGINALS"]
    for attempt in range(60):
        try:
            client.head_bucket(Bucket=bucket)
            print("Private object bucket is ready.")
            return
        except EndpointConnectionError:
            pass
        except ClientError as exc:
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if status == 404:
                client.create_bucket(Bucket=bucket)
                print("Created private object bucket.")
                return
            if status not in (500, 502, 503, 504):
                raise RuntimeError("Object bucket initialization was rejected.") from None
        if attempt < 59:
            time.sleep(1)
    raise RuntimeError("Object storage did not become ready within the initialization window.")


if __name__ == "__main__":
    main()
