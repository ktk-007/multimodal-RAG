# Embeddable chat widget

Add an AI assistant that answers from your documents to any website with one line. It works with plain HTML, WordPress, Webflow, Shopify, React and others:

```html
<script src="https://rag.your-domain.com/widget.js" data-key="pk_xxx" defer></script>
```

The widget lives in a Shadow DOM, so it doesn't conflict with your site's CSS. It streams answers and shows cited images, charts, tables and links.

![Widget](images/widget.png)

## 1. Create a collection for the site

Each site, team or customer gets its own **collection**: a separate knowledge base with its own public key, allowed origins and branding.

```bash
curl -X POST https://rag.your-domain.com/api/collections \
  -H "X-API-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
  -d '{
        "name": "acme-docs",
        "title": "Acme Help Center",
        "allowed_origins": ["https://www.acme.com", "https://acme.com"],
        "brand": {
          "app_name": "Acme Assistant",
          "primary_color": "#0f766e",
          "logo_url": "https://www.acme.com/logo.png",
          "welcome": "Hi! Ask me anything about Acme products.",
          "placeholder": "Ask about pricing, setup, warranty…"
        }
      }'
```

The response contains `"public_key": "pk_…"`. You can also do all of this from the interactive API docs at `/docs`.

## 2. Add documents to that collection

```bash
curl -X POST https://rag.your-domain.com/api/ingest/files \
  -H "X-API-Key: $ADMIN_API_KEY" -F collection=acme-docs \
  -F files=@manual.pdf -F files=@pricing.pdf

curl -X POST https://rag.your-domain.com/api/ingest/url \
  -H "X-API-Key: $ADMIN_API_KEY" -H "Content-Type: application/json" \
  -d '{"url": "https://www.acme.com/faq", "collection": "acme-docs"}'
```

## 3. Paste the script tag

```html
<script src="https://rag.your-domain.com/widget.js" data-key="pk_xxx" defer></script>
```

| Attribute | Default | Meaning |
|---|---|---|
| `data-key` | (required) | The collection's public key |
| `data-title` | collection brand | Header title (overrides the brand) |
| `data-color` | collection brand | Accent color (overrides the brand) |
| `data-position` | `right` | `left` or `right` |
| `data-open` | `false` | `true` opens the chat on page load |

## Security model

- **Public keys (`pk_…`) are safe to put in HTML.** They can only chat and search their own collection. They can't upload, delete or see other collections.
- Requests with a public key are accepted only from the collection's `allowed_origins`, checked against the browser `Origin` header. An empty list allows any origin, which is fine for testing but not for production.
- Each visitor IP is rate limited (`PUBLIC_RATE_LIMIT_PER_MIN`, default 30 per minute).
- If a key leaks, rotate it with `POST /api/collections/{name}/rotate-key` and update the script tag.
- The admin key must never be put in a web page.

## Build your own UI instead

Use the API directly. See [API.md](API.md). `POST /api/chat` streams Server-Sent Events with the sources first, then tokens, then the cited numbers.
