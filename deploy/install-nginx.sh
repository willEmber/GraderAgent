#!/usr/bin/env bash
set -euo pipefail

if [[ $(id -u) -ne 0 ]]; then
    echo 'Run this script with sudo.' >&2
    exit 1
fi

if grep -q 'listen 443 ssl' "$(dirname "${BASH_SOURCE[0]}")/grader.bingwenfeng.com.nginx.conf"; then
    echo 'HTTPS templates are active; use deploy/install-https.sh for this host.' >&2
    exit 1
fi

source_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
nginx_dir=/etc/nginx
default_link=$nginx_dir/sites-enabled/default
domain_config=$nginx_dir/conf.d/grader.bingwenfeng.com.conf
deny_config=$nginx_dir/conf.d/00-grader-default-deny.conf

if [[ -e $domain_config || -e $deny_config ]]; then
    echo 'GraderAgent Nginx configuration already exists; inspect it before replacing.' >&2
    exit 1
fi
if [[ -e $default_link && ! -L $default_link ]]; then
    echo 'Existing default site is not a symlink; inspect it before replacing.' >&2
    exit 1
fi
previous_default=''
if [[ -L $default_link ]]; then
    previous_default=$(readlink "$default_link")
    if [[ $previous_default != /etc/nginx/sites-available/default ]]; then
        echo 'Unexpected default site target; inspect it before replacing.' >&2
        exit 1
    fi
fi

install -m 644 "$source_dir/grader.bingwenfeng.com.nginx.conf" "$domain_config"
install -m 644 "$source_dir/grader-default-deny.nginx.conf" "$deny_config"
if [[ -n $previous_default ]]; then
    rm "$default_link"
fi

if ! nginx -t || ! systemctl reload nginx; then
    rm -f "$domain_config" "$deny_config"
    if [[ -n $previous_default ]]; then
        ln -s "$previous_default" "$default_link"
    fi
    nginx -t
    systemctl reload nginx
    echo 'Nginx setup failed; previous default site restored.' >&2
    exit 1
fi

echo 'GraderAgent domain route installed; unmatched hosts return HTTP 403.'
