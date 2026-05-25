# Deploy Site Watcher to Production

## Blockers (Ned)

| Blocker | Signup URL | What we need |
|---------|-----------|--------------|
| **GitHub PAT** | https://github.com/settings/tokens/new | `repo` scope. Set as `GH_TOKEN`. |
| **Vercel account** | https://vercel.com/signup | Free tier. |
| **Gumroad account** | https://app.gumroad.com/signup | Free listing. |

## Step 1: Push to GitHub

```bash
cd /opt/data/repos/site-watcher
gh auth login --with-token <<< "$GH_TOKEN"
gh repo create site-watcher --public --source=. --push
```

## Step 2: Deploy to Vercel

```bash
cd /opt/data/repos/site-watcher
cat > vercel.json << 'JSON'
{
  "builds": [{ "src": "app.py", "use": "@vercel/python" }],
  "routes": [{ "src": "/(.*)", "dest": "app.py" }]
}
JSON
vercel && vercel --prod
```

## Step 3: List on Gumroad

- **Name:** Site Watcher
- **Price:** €7/month
- **Description:** Monitor any website for changes. SHA-256 content hashing,
  line-level diff summaries, one-click check. Get alerted when competitors
  update pricing, blogs publish, or any page changes.

## What's done

- ✅ Flask API + web UI
- ✅ SHA-256 change detection
- ✅ 26 tests, all passing
- ✅ Dockerfile ready
