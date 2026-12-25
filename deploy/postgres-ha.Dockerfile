# PostgreSQL with Patroni: streaming replication and automatic failover, coordinated through etcd.
FROM postgres:17-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends python3-pip python3-psycopg2 curl \
    && pip3 install --no-cache-dir --break-system-packages "patroni[etcd3]>=4.0,<5" \
    && rm -rf /var/lib/apt/lists/*
COPY deploy/patroni.yml /etc/patroni.yml
USER postgres
ENTRYPOINT ["patroni", "/etc/patroni.yml"]
