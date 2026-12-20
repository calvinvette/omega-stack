FROM docker.io/apache/kafka:4.4.0

# Keep the Aiven remote log manager and its S3 backend off Kafka's main classpath.
ARG VERSION=1.2.1
RUN set -eu; \
    base="https://github.com/Aiven-Open/tiered-storage-for-apache-kafka/releases/download/v${VERSION}"; \
    cd /tmp; \
    wget -q -O core.tgz "$base/core-${VERSION}.tgz"; \
    wget -q -O s3.tgz "$base/s3-${VERSION}.tgz"; \
    echo '8dab47726d459b9764796eca4952cfab79b1784ede93265911e423b83c11717a  core.tgz' | sha256sum -c -; \
    echo '9ae476e0f4a69e00a8adfa014e40ee179ee387bd92f58f02974f0cd942f18982  s3.tgz' | sha256sum -c -; \
    mkdir /opt/kafka/tiered-storage; \
    for archive in core.tgz s3.tgz; do \
        tar -xzf "$archive" -C /opt/kafka/tiered-storage --strip-components=1; \
        rm "$archive"; \
    done
