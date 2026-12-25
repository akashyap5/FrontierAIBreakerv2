# Putting the dashboard on a website

The dashboard can be served to a short list of people through Cloudflare. It runs on your own always-on machine; a
Cloudflare tunnel connects that machine to a web address, and Cloudflare Access asks each visitor for an emailed code.

| | On the machine (`localhost:8787`) | Website, owner | Website, guest |
|---|---|---|---|
| View runs, boards, files, saved explanations | yes | yes | yes |
| Edit notes, mark reviewed, submit | yes | yes | yes |
| Explain failure, Diagnose, Discuss with Claude | yes | yes | no |
| Move to review, remove, fetch files from R2 | yes | yes | no |
| Redo the analysis, re-author with Ergo, rerun Opus | yes | yes | no |
| Start or stop runs from the launcher | yes | no | no |

Claude's answers run on the machine's own Claude login. That is a personal subscription, which may not answer other
people's requests, so only the owner's email gets the Claude buttons. Nobody logs in to Claude on the website.
Re-author jobs also spend the owner's Bedrock money. They run from the improvement notes, which guests can edit: read
the notes before starting one.

## Set up once

1. **Machine.** Clone the repo to `~/ee-rlvr-project` (the Opus rerun looks for it there) and install it
   (`pip install -r requirements.txt`), and sign in to Claude Code there. Runs and reviews come from R2 by themselves. On Windows use WSL.
   Re-author jobs also need the worker pods (`make image`, `make deploy`), the Ergo image `ee-pi:trial`
   (`breaker_loop/rounds/pi_trial/image`), and the Bedrock and R2 keys in the shell that starts the dashboard. To see
   what is still missing: `.venv/bin/python -m orchestrator.job_readiness` (the website prints the same when it starts).
2. **Sign-in page.** In Cloudflare Zero Trust, add the one-time PIN login method. Then add a self-hosted Access
   application for the address (for example `review.<your domain>`), with an Allow policy naming each email. Do this
   before the tunnel, so the address is never open. The domain has to be on your Cloudflare account.
3. **Settings.** Copy `configs/site.env.example` to `configs/site.env` and fill in the address, the team domain, the
   application's audience (AUD) tag and the emails. An email has to be in both this file and the Access policy.
4. **Tunnel.** In Zero Trust, create a Cloudflare Tunnel, run the install command it shows on the machine (it contains
   a secret token: do not share it), and point the address at `http://localhost:8788`. Never point it at port 8787,
   which has no sign-in.
5. **Start it:** `python -m orchestrator.dashboard --site`

The machine that starts the website takes over the review list, and from then on reviews are edited there. The
dashboards of your other machines show a copy; "Move to review" on them uploads the task and it appears on the website
within a few minutes. To move the website to another machine, stop it and start it there.

To remove someone, delete their email from `configs/site.env` and restart, and delete it from the Access policy.

## How it is protected

- Both ports listen on the machine itself only; the tunnel is the only way in.
- Every website request, the page itself included, needs Cloudflare's signature for this application and an email on
  the list. The dashboard checks it again itself (`orchestrator/site_access.py`).
- Claude can only read files, only inside the project folder, and not `.git` or `configs/site.env`.
