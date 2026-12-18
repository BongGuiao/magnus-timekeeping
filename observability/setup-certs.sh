#!/bin/bash
set -euo pipefail

if [ -s /public-ca/ca.crt ] \
  && [ -s /node-certs/elasticsearch.crt ] && [ -s /node-certs/elasticsearch.key ] \
  && [ -s /kibana-certs/kibana.crt ] && [ -s /kibana-certs/kibana.key ]; then
  echo "Existing certificates retained. Check their expiry before deployment."
  exit 0
fi

if [ -e /public-ca/ca.crt ] \
  || [ -e /node-certs/elasticsearch.crt ] || [ -e /node-certs/elasticsearch.key ] \
  || [ -e /kibana-certs/kibana.crt ] || [ -e /kibana-certs/kibana.key ]; then
  echo "Incomplete certificates found. Restore a complete certificate set before retrying." >&2
  exit 1
fi

umask 027
mkdir /tmp/magnus-certificates
trap 'rm -rf /tmp/magnus-certificates' EXIT
cd /tmp/magnus-certificates
certutil=/usr/share/elasticsearch/bin/elasticsearch-certutil

"$certutil" ca --silent --pem --out /tmp/magnus-certificates/ca.zip
unzip -q ca.zip
for name in elasticsearch kibana; do
  "$certutil" cert --silent --pem --name "$name" --dns "$name,localhost" \
    --ip 127.0.0.1 --ca-cert /tmp/magnus-certificates/ca/ca.crt \
    --ca-key /tmp/magnus-certificates/ca/ca.key --out "/tmp/magnus-certificates/$name.zip"
  unzip -q "$name.zip"
done

cp ca/ca.crt /public-ca/ca.crt
cp elasticsearch/elasticsearch.crt elasticsearch/elasticsearch.key /node-certs/
cp kibana/kibana.crt kibana/kibana.key /kibana-certs/
chown 1000:0 /public-ca /node-certs /kibana-certs \
  /public-ca/ca.crt /node-certs/elasticsearch.crt /node-certs/elasticsearch.key \
  /kibana-certs/kibana.crt /kibana-certs/kibana.key
chmod 750 /public-ca /node-certs /kibana-certs
chmod 644 /public-ca/ca.crt /node-certs/elasticsearch.crt /kibana-certs/kibana.crt
chmod 640 /node-certs/elasticsearch.key /kibana-certs/kibana.key
echo "Certificates created. Private keys are isolated from Filebeat and the application."
