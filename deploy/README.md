# GraderAgent deployment

The frontend is built with `cd web && npm ci && npm run build`. The Python
environment is installed with `uv sync --locked`. The user service in
`grader-agent.service` runs the app on `127.0.0.1:18765` with an isolated
`workspace/production` directory. It reads the existing `.env` file from the
repository root; keep that file readable only by the service user.

To enable the service as `sanli`:

```bash
systemctl --user link /data/work/GraderAgent/deploy/grader-agent.service
systemctl --user enable --now grader-agent.service
loginctl enable-linger sanli
```

An administrator must install the HTTPS route after placing the supplied
certificate archive at the repository root:

```bash
cd /data/work/GraderAgent
sudo bash deploy/install-https.sh
```

The installer checks that the current HTTP configuration matches the one it
expects, validates the certificate and private key, copies them to
`/etc/nginx/ssl`, validates Nginx configuration, and reloads Nginx. It restores
the previous HTTP configuration if installation fails. Port 80 redirects the
domain to HTTPS; direct IP and unmatched Host requests on ports 80 and 443
return HTTP 403 (an HTTPS IP client must first bypass the certificate name
mismatch to see the 403). Other Nginx ports are left alone. The app still
requires its own login. The certificate expires on January 10, 2027.

Verify from this host after installation:

```bash
curl --noproxy '*' -I http://grader.bingwenfeng.com/
curl --noproxy '*' -I https://grader.bingwenfeng.com/
curl --noproxy '*' -I http://10.154.24.22/
curl --noproxy '*' -k -I https://10.154.24.22/
```

Expected status codes are 301, 200, 403, and 403. `www.grader.bingwenfeng.com`
is covered by the certificate, but this deployment serves only the requested
`grader.bingwenfeng.com` host.

Set `GRADER_DEFAULT_BATCH` in the service environment to select the initial
batch on the overview after login. The overview selector can open any batch.
