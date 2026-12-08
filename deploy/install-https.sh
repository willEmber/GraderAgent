#!/usr/bin/env bash
set -euo pipefail

if [[ $(id -u) -ne 0 ]]; then
    echo 'Run this script with sudo.' >&2
    exit 1
fi

source_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo_dir=$(cd "$source_dir/.." && pwd)
archive=$repo_dir/27803180_www.grader.bingwenfeng.com_nginx.zip
domain_config=/etc/nginx/conf.d/grader.bingwenfeng.com.conf
deny_config=/etc/nginx/conf.d/00-grader-default-deny.conf
cert_dir=/etc/nginx/ssl
cert_file=$cert_dir/grader.bingwenfeng.com.pem
key_file=$cert_dir/grader.bingwenfeng.com.key
old_domain_hash=0023461d3b7404c4090c7ef2a9958be4b1d2a4243c80af5e326702439f4703b9
old_deny_hash=26a7f0a17eaf09b25fcc57f968c88b072b188698e8cb0f9ab0c44d771be7314a

if [[ ! -f $archive || ! -f $domain_config || ! -f $deny_config ]]; then
    echo 'Certificate archive or existing GraderAgent Nginx configuration is missing.' >&2
    exit 1
fi
if [[ -e $cert_file || -e $key_file ]]; then
    echo 'TLS files already exist; inspect them before replacing.' >&2
    exit 1
fi
if [[ $(sha256sum "$domain_config" | cut -d' ' -f1) != "$old_domain_hash" ||
      $(sha256sum "$deny_config" | cut -d' ' -f1) != "$old_deny_hash" ]]; then
    echo 'Installed Nginx configuration differs from the expected HTTP version.' >&2
    exit 1
fi

scratch=$(mktemp -d)
chmod 700 "$scratch"
trap 'rm -rf "$scratch"' EXIT
unzip -p "$archive" www.grader.bingwenfeng.com.pem > "$scratch/cert.pem"
unzip -p "$archive" www.grader.bingwenfeng.com.key > "$scratch/cert.key"
openssl x509 -in "$scratch/cert.pem" -noout -checkend 0 >/dev/null
hostname_check=$(openssl x509 -in "$scratch/cert.pem" -noout -checkhost grader.bingwenfeng.com)
if [[ $hostname_check != 'Hostname grader.bingwenfeng.com does match certificate' ]]; then
    echo 'Certificate does not cover grader.bingwenfeng.com.' >&2
    exit 1
fi
cert_pub=$(openssl x509 -in "$scratch/cert.pem" -pubkey -noout | openssl pkey -pubin -outform DER | sha256sum | cut -d' ' -f1)
key_pub=$(openssl pkey -in "$scratch/cert.key" -pubout -outform DER | sha256sum | cut -d' ' -f1)
if [[ $cert_pub != "$key_pub" ]]; then
    echo 'Certificate and private key do not match.' >&2
    exit 1
fi

cp -p "$domain_config" "$scratch/domain.conf"
cp -p "$deny_config" "$scratch/deny.conf"
install -d -m 700 "$cert_dir"

if install -m 644 "$scratch/cert.pem" "$cert_file" &&
   install -m 600 "$scratch/cert.key" "$key_file" &&
   install -m 644 "$source_dir/grader.bingwenfeng.com.nginx.conf" "$domain_config" &&
   install -m 644 "$source_dir/grader-default-deny.nginx.conf" "$deny_config" &&
   nginx -t &&
   systemctl reload nginx; then
    echo 'HTTPS enabled for grader.bingwenfeng.com; HTTP redirects to HTTPS.'
else
    cp -p "$scratch/domain.conf" "$domain_config"
    cp -p "$scratch/deny.conf" "$deny_config"
    rm -f "$cert_file" "$key_file"
    nginx -t && systemctl reload nginx || true
    echo 'HTTPS setup failed; previous HTTP configuration restored.' >&2
    exit 1
fi
