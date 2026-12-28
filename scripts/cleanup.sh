#!/usr/bin/env bash
# Projenin oluşturduğu TÜM AWS kaynaklarını siler (beklenmedik maliyeti önlemek için).
#
# Sıra önemlidir: IoT politikası, sertifikalara bağlıyken silinemez. Bu yüzden
# önce cihaz sertifikaları ve Thing'ler, sonra CloudFormation yığını silinir.
#
# Kullanım:  ./scripts/cleanup.sh
set -euo pipefail
cd "$(dirname "$0")/.."

STACK_NAME="${STACK_NAME:-iot-sensor-platform}"
export AWS_DEFAULT_REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-eu-north-1}}"
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
ARTIFACT_BUCKET="${ARTIFACT_BUCKET:-iot-sensor-artifacts-$ACCOUNT_ID-$AWS_DEFAULT_REGION}"

echo "Silinecekler ($AWS_DEFAULT_REGION, hesap $ACCOUNT_ID):"
echo "  - certs/ altindaki cihaz sertifikalari ve Thing kayitlari"
echo "  - CloudFormation yigini: $STACK_NAME (EC2 ve uzerindeki TUM sensor verisi dahil)"
echo "  - S3 kovasi: $ARTIFACT_BUCKET"
echo "  - Butce uyarisi: $STACK_NAME-aylik"
read -r -p "Devam etmek icin 'sil' yazin: " ANSWER
[[ "$ANSWER" == "sil" ]] || { echo "Vazgecildi."; exit 1; }

POLICY_NAME="$(aws cloudformation describe-stacks --stack-name "$STACK_NAME" \
  --query "Stacks[0].Outputs[?OutputKey=='DevicePolicyName'].OutputValue" --output text 2>/dev/null || true)"

shopt -s nullglob
for ARN_FILE in certs/*/certificate.arn; do
  THING="$(basename "$(dirname "$ARN_FILE")")"
  CERT_ARN="$(cat "$ARN_FILE")"
  CERT_ID="${CERT_ARN##*/}"
  echo "[$THING] sertifika ve Thing siliniyor"
  aws iot detach-thing-principal --thing-name "$THING" --principal "$CERT_ARN" 2>/dev/null || true
  if [[ -n "$POLICY_NAME" && "$POLICY_NAME" != "None" ]]; then
    aws iot detach-policy --policy-name "$POLICY_NAME" --target "$CERT_ARN" 2>/dev/null || true
  fi
  aws iot update-certificate --certificate-id "$CERT_ID" --new-status INACTIVE 2>/dev/null || true
  aws iot delete-certificate --certificate-id "$CERT_ID" --force-delete 2>/dev/null || true
  aws iot delete-thing --thing-name "$THING" 2>/dev/null || true
  rm -rf "certs/$THING"
done

echo "Yigin siliniyor (Lambda ag arayuzleri nedeniyle birkac dakika surebilir)..."
aws cloudformation delete-stack --stack-name "$STACK_NAME"
aws cloudformation wait stack-delete-complete --stack-name "$STACK_NAME"

if aws s3api head-bucket --bucket "$ARTIFACT_BUCKET" 2>/dev/null; then
  aws s3 rb "s3://$ARTIFACT_BUCKET" --force
fi

aws budgets delete-budget --account-id "$ACCOUNT_ID" --budget-name "$STACK_NAME-aylik" 2>/dev/null || true

echo "Temizlik tamam. Konsolda EC2, IoT Core, Lambda ve CloudFormation sayfalarini kontrol edin."
