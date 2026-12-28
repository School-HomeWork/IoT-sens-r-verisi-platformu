#!/usr/bin/env bash
# Tüm AWS altyapısını kurar veya günceller (CloudFormation).
#
# AWS CloudShell'de çalıştırılmak üzere yazılmıştır: AWS CLI hazırdır ve
# konsol oturumunuzun yetkilerini kullanır, bilgisayarınıza anahtar indirmezsiniz.
#
# Kullanım:
#   export ALERT_EMAIL="siz@example.com"
#   export MY_IP="85.100.20.30"        # tarayıcınızda https://checkip.amazonaws.com
#   export REPO_URL="https://github.com/School-HomeWork/IoT-sens-r-verisi-platformu.git"
#   ./scripts/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."

STACK_NAME="${STACK_NAME:-iot-sensor-platform}"
export AWS_DEFAULT_REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-eu-north-1}}"

: "${ALERT_EMAIL:?ALERT_EMAIL tanimli olmali (uyari e-postasi adresi)}"
: "${MY_IP:?MY_IP tanimli olmali (kendi genel IP adresiniz; CloudShell IP adresi DEGIL)}"
: "${REPO_URL:?REPO_URL tanimli olmali (bu deponun herkese acik https adresi)}"

if ! [[ "$MY_IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
  echo "MY_IP bir IPv4 adresi olmali (ornek 85.100.20.30), verilen: $MY_IP" >&2
  exit 1
fi

# --- Gizli değerler: ilk çalıştırmada üretilir, sonra aynen yeniden kullanılır.
# InfluxDB yalnızca ilk açılışta kurulduğu için token sonradan değişmemelidir.
SECRETS_FILE=".deploy-secrets"
if [[ ! -f "$SECRETS_FILE" ]]; then
  umask 077
  {
    echo "INFLUX_PASSWORD=$(openssl rand -hex 12)"
    echo "INFLUX_TOKEN=$(openssl rand -hex 32)"
    echo "GRAFANA_ADMIN_PASSWORD=$(openssl rand -hex 12)"
  } > "$SECRETS_FILE"
  echo "Yeni parolalar uretildi ve $SECRETS_FILE dosyasina yazildi (depoya girmez)."
fi
# shellcheck disable=SC1090
source "$SECRETS_FILE"

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
echo "Hesap: $ACCOUNT_ID  Bolge: $AWS_DEFAULT_REGION  Yigin: $STACK_NAME"

# --- Ağ: varsayılan VPC ve onun genel alt ağları
VPC_ID="${VPC_ID:-$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)}"
if [[ -z "$VPC_ID" || "$VPC_ID" == "None" ]]; then
  echo "Bu bolgede varsayilan VPC yok. VPC_ID ve SUBNET_IDS degiskenlerini elle verin." >&2
  exit 1
fi
SUBNET_IDS="${SUBNET_IDS:-$(aws ec2 describe-subnets \
  --filters "Name=vpc-id,Values=$VPC_ID" Name=default-for-az,Values=true \
  --query 'Subnets[].SubnetId' --output text | tr '\t' ',')}"
if [[ -z "$SUBNET_IDS" ]]; then
  echo "VPC $VPC_ID icinde alt ag bulunamadi." >&2
  exit 1
fi
echo "VPC: $VPC_ID  Alt aglar: $SUBNET_IDS"

# --- Lambda kod paketleri için S3 kovası
ARTIFACT_BUCKET="${ARTIFACT_BUCKET:-iot-sensor-artifacts-$ACCOUNT_ID-$AWS_DEFAULT_REGION}"
if ! aws s3api head-bucket --bucket "$ARTIFACT_BUCKET" 2>/dev/null; then
  aws s3 mb "s3://$ARTIFACT_BUCKET"
  aws s3api put-public-access-block --bucket "$ARTIFACT_BUCKET" \
    --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
fi

# functions/ klasörlerini zipleyip S3'e yükler ve şablondaki yolları günceller.
aws cloudformation package \
  --template-file infra/template.yaml \
  --s3-bucket "$ARTIFACT_BUCKET" \
  --output-template-file packaged.yaml >/dev/null

aws cloudformation deploy \
  --template-file packaged.yaml \
  --stack-name "$STACK_NAME" \
  --capabilities CAPABILITY_IAM \
  --no-fail-on-empty-changeset \
  --tags Project=iot-sensor-platform \
  --parameter-overrides \
    "VpcId=$VPC_ID" \
    "SubnetIds=$SUBNET_IDS" \
    "MyIpCidr=$MY_IP/32" \
    "RepoUrl=$REPO_URL" \
    "RepoBranch=${REPO_BRANCH:-main}" \
    "InstanceType=${INSTANCE_TYPE:-t3.micro}" \
    "AlertEmail=$ALERT_EMAIL" \
    "TempThreshold=${TEMP_THRESHOLD:-30}" \
    "HumidityThreshold=${HUMIDITY_THRESHOLD:-80}" \
    "AlertCooldownSeconds=${ALERT_COOLDOWN_SECONDS:-300}" \
    "InfluxPassword=$INFLUX_PASSWORD" \
    "InfluxToken=$INFLUX_TOKEN" \
    "GrafanaAdminPassword=$GRAFANA_ADMIN_PASSWORD"

# --- Maliyet koruması: aylık bütçe uyarısı.
# CloudFormation'ın bütçe kaynağı her bölgede bulunmadığı için CLI ile oluşturulur.
if [[ "${CREATE_BUDGET:-true}" == "true" ]]; then
  BUDGET_NAME="$STACK_NAME-aylik"
  if aws budgets describe-budget --account-id "$ACCOUNT_ID" --budget-name "$BUDGET_NAME" >/dev/null 2>&1; then
    echo "Butce uyarisi zaten var: $BUDGET_NAME"
  elif aws budgets create-budget --account-id "$ACCOUNT_ID" \
      --budget "BudgetName=$BUDGET_NAME,BudgetLimit={Amount=${MONTHLY_BUDGET_USD:-5},Unit=USD},TimeUnit=MONTHLY,BudgetType=COST" \
      --notifications-with-subscribers "Notification={NotificationType=ACTUAL,ComparisonOperator=GREATER_THAN,Threshold=80,ThresholdType=PERCENTAGE},Subscribers=[{SubscriptionType=EMAIL,Address=$ALERT_EMAIL}]"; then
    echo "Butce uyarisi olusturuldu: $BUDGET_NAME (aylik ${MONTHLY_BUDGET_USD:-5} USD, %80'de e-posta)"
  else
    echo "UYARI: Butce olusturulamadi. Billing > Budgets sayfasindan elle olusturun." >&2
  fi
fi

echo
echo "=== Yigin ciktilari ==="
aws cloudformation describe-stacks --stack-name "$STACK_NAME" \
  --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output table

cat <<MSG

Siradaki adimlar:
  1. $ALERT_EMAIL adresine gelen "AWS Notification - Subscription Confirmation"
     e-postasindaki baglantiya tiklayin (yoksa uyari e-postasi gelmez).
  2. EC2 kurulumunun bitmesi icin 3-4 dakika bekleyin, sonra GrafanaUrl adresini acin.
     Kullanici: admin   Parola: $SECRETS_FILE dosyasindaki GRAFANA_ADMIN_PASSWORD
  3. Cihazlari kaydedin:   ./scripts/provision_devices.sh 3
MSG
