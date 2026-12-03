# Website email verification

The `/en/register` and `/ru/register` pages now create a user only after the browser submits a valid six-digit email code. New accounts are active and their Profile status is `approved`; the old admin approval step is not part of new registration. Existing active, pending, rejected, and disabled users are not changed.

## Deploy

Use the existing Python environment and install the repository requirements as usual. Apply the new standalone app migration before restarting the website:

```sh
python manage.py migrate registration
python manage.py collectstatic --noinput
python manage.py check
```

`registration` has its own committed migration and depends only on Django auth. No migration of the existing apps or fake-initial operation is required for this feature. Restart the website workers after deployment. SMTP must accept outgoing mail for the configured `DEFAULT_FROM_EMAIL`; timeout is 10 seconds. `EMAIL_BACKEND` can be overridden with an environment variable (the default remains SMTP).

If nginx or another reverse proxy runs in front of Django, set `REGISTRATION_TRUSTED_PROXIES` to the actual directly trusted proxy addresses/networks, for example `127.0.0.1/32,::1/128`. Only a trusted direct peer can supply forwarded client addresses; an arbitrary client cannot bypass the rate limit with a spoofed header. Configure the proxy to append the real client IP to `X-Forwarded-For`. Without this setting, limits use `REMOTE_ADDR`.

Run cleanup regularly using the existing server scheduler:

```sh
python manage.py cleanup_registrations
```

Drafts expire after 24 hours. Successful drafts immediately discard their password hash, code digest and personal detail payload. A separate `VerifiedEmail` record stores the verified registration address and timestamp. This records the registration address; changing an email later through the profile is outside this registration flow.

## Behavior and limits

- Cryptographically random six-digit code, 10-minute lifetime; a resend replaces the previous code.
- Browser session and CSRF binding; no plaintext password or code in the database/session. Passwords use Django's configured password hasher; code digests use keyed SHA-256 HMAC and constant-time comparison.
- Resend cooldown: 60 seconds, shared by destination across browsers and sessions. Five incorrect attempts lock the challenge for 15 minutes. A new code must be requested after that lock. Resending before a lock does not replenish the attempt budget.
- Database-backed limits across workers: 60 form submissions, 20 valid registration starts, 20 resend requests, and 30 verification submissions per IP per hour; at most five emails per destination per hour and ten emails per draft. Buckets use fixed UTC-hour windows. Responses include `Retry-After` when rate limited.
- Pending drafts do not reserve usernames or addresses. Final identity locks and duplicate checks prevent competing verified drafts from creating multiple users for the same identity through this flow.
- Mail errors roll back code replacement and account drafts; failed resends preserve the prior code. Verification and profile creation are atomic. Retrying a completed form does not recreate or reactivate an account.
- Refresh resumes the session, stale tabs cannot act on a newer draft, and changing details invalidates the old draft and clears the password. Regular POSTs also work without JavaScript.

## Validation

```sh
python manage.py test registration --settings=project.registration_test_settings
python manage.py makemigrations registration --check --dry-run --settings=project.registration_test_settings
```

The test settings use an in-memory SQLite database and Django's in-memory email backend, never the configured database or real SMTP. Existing apps without committed migrations are synchronized only in that isolated test database. Registration's migration is executed normally. To run the same tests against PostgreSQL in CI, provide an isolated test database configuration and the required create-test-database permissions; do not point tests at production.

## Sign-in after verification

Login pages and the same-origin `/en/login/csrf/` (or `/ru/login/csrf/`) preparation endpoint send `no-store` headers. Immediately before a login POST, the browser fetches a fresh CSRF token; it also detects a login completed in another tab and avoids posting the old form again. Duplicate submissions are blocked while preparing sign-in. A failed preparation leaves the form available for retry and does not transmit credentials.

Without JavaScript, normal CSRF-protected form submission remains available. An expired or mismatched sign-in form gets a fresh form with a clear message, preserving only the username and asking for the password again. The server never authenticates or replays credentials after a CSRF rejection. Next-page redirects are restricted to this website. This does not change external Cloudflare/WAF decisions; those must be diagnosed using the actual failed response or server logs if they recur.
