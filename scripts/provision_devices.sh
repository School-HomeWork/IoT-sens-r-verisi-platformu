#!/usr/bin/env bash
# Sanal cihazları AWS IoT Core'a kaydeder.
#
# Her cihaz için: bir "Thing", o cihaza özel X.509 sertifikası ve özel anahtar
# oluşturur; sertifikayı cihaz politikasına ve Thing'e bağlar. Dosyalar
# certs/<cihaz>/ altına yazılır (bu klasör depoya girmez).
#
# Kullanım:  ./scripts/provision_devices.sh [cihaz_sayisi=3]
set -euo pipefail
cd "$(dirname "$0")/.."

COUNT="${1:-3}"
STACK_NAME="${STACK_NAME:-iot-sensor-platform}"
export AWS_DEFAULT_REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-eu-central-1}}"

if ! [[ "$COUNT" =~ ^[0-9]+$ ]] || (( COUNT < 1 || COUNT > 50 )); then
  echo "Cihaz sayisi 1-50 arasinda olmali." >&2
  exit 1
fi

POLICY_NAME="$(aws cloudformation describe-stacks --stack-name "$STACK_NAME" \
  --query "Stacks[0].Outputs[?OutputKey=='DevicePolicyName'].OutputValue" --output text)"
if [[ -z "$POLICY_NAME" || "$POLICY_NAME" == "None" ]]; then
  echo "Yigin ciktisinda DevicePolicyName yok. Once ./scripts/deploy.sh calistirin." >&2
  exit 1
fi

umask 077
mkdir -p certs

for i in $(seq 1 "$COUNT"); do
  THING="$(printf 'dev-%02d' "$i")"
  DIR="certs/$THING"

  if [[ -f "$DIR/certificate.arn" ]]; then
    echo "[$THING] zaten kayitli, atlandi"
    continue
  fi
  mkdir -p "$DIR"

  if ! aws iot describe-thing --thing-name "$THING" >/dev/null 2>&1; then
    aws iot create-thing --thing-name "$THING" >/dev/null
  fi

  CERT_ARN="$(aws iot create-keys-and-certificate --set-as-active \
    --certificate-pem-outfile "$DIR/certificate.pem" \
    --private-key-outfile "$DIR/private.key" \
    --public-key-outfile "$DIR/public.key" \
    --query certificateArn --output text)"
  echo "$CERT_ARN" > "$DIR/certificate.arn"

  aws iot attach-policy --policy-name "$POLICY_NAME" --target "$CERT_ARN"
  aws iot attach-thing-principal --thing-name "$THING" --principal "$CERT_ARN"
  echo "[$THING] kaydedildi"
done

# Sunucu kimliğini doğrulamak için Amazon'un kök sertifikası
if [[ ! -f certs/AmazonRootCA1.pem ]]; then
  curl -fsS https://www.amazontrust.com/repository/AmazonRootCA1.pem -o certs/AmazonRootCA1.pem
fi

ENDPOINT="$(aws iot describe-endpoint --endpoint-type iot:Data-ATS --query endpointAddress --output text)"

cat <<MSG

Cihazlar hazir. Simulatoru baslatmak icin:

  pip install --user -r requirements.txt
  python3 simulator/simulator.py --mode aws --host $ENDPOINT \\
      --cert-dir certs --ca certs/AmazonRootCA1.pem --devices $COUNT \\
      --spike-device dev-02 --spike-after 90 --spike-duration 60
MSG
