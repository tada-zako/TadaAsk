---
description: Register your website, embed the TadaAsk widget, and customize the launcher, panel and theme.
---

# Widget guide

Visitors can ask questions without leaving your website. In this example, the widget appears on **`docs.example.com`** and TadaAsk runs on **`ask.example.com`**.

Before you start, [set up a knowledge base](./quick-start.md#sources) and select a visitor model for the project.

## Register your site {#origin}

Open the project in the console. Under **Widget deployments**, choose **Create widget**. Enter a name and the site origin, leave the widget enabled and save it.

For a page at `https://docs.example.com/guide/install`, enter `https://docs.example.com`. Keep the scheme, hostname and any non-default port. Omit the path, query and fragment. Register a development site such as `http://localhost:5173` separately.

| Setting | Example |
| --- | --- |
| Site origin where visitors read your pages | `https://docs.example.com` |
| API that receives questions | `https://ask.example.com/api` |
| Module that loads the widget | `https://ask.example.com/widget/tada-ask-widget.js` |

## Embed the widget {#embed}

Choose **Deploy** on the widget row. Copy both parts of the generated snippet just before the closing `</body>` tag. If your pages share a layout, include it once in that layout.

```html
<script type="module" src="https://ask.example.com/widget/tada-ask-widget.js"></script>

<tada-ask-widget
  api-base-url="https://ask.example.com/api"
  project-uid="your-project-uid"
  widget-uid="your-widget-uid"
></tada-ask-widget>
```

Replace the example URLs and both UIDs with the values from your console. Keep `type="module"`. The UIDs identify your project and widget. Configure model credentials only in the console.

Reload the host page. Open the button in the bottom right and ask a question covered by one of your public sources. Check the answer and its citations.

## Button position {#button-position}

The button starts in the bottom right. <mark>To move it to the bottom left, set `launcher-position` to `bottom-left`.</mark>

The open panel has its own `panel-align` setting. It accepts `left`, `center` or the default `right`. To align both to the left, keep the module script above and add the two highlighted attributes to your existing widget.

```html{5-6}
<tada-ask-widget
  api-base-url="https://ask.example.com/api"
  project-uid="your-project-uid"
  widget-uid="your-widget-uid"
  launcher-position="bottom-left"
  panel-align="left"
></tada-ask-widget>
```

If the button overlaps another control, use the horizontal and vertical offsets below.

## Title and theme {#appearance}

Set `assistant-title` for the panel title, `placeholder` for the input hint and `logo-url` for the icon.

The widget uses Shadow DOM. Add these public CSS variables to your site's stylesheet to customize the widget.

```css
tada-ask-widget {
  --tada-widget-accent: #24d3b6;
  --tada-widget-accent-foreground: #101011;
  --tada-widget-launcher-size: 52px;
  --tada-widget-offset-x: 20px;
  --tada-widget-offset-y: 20px;
}
```

The button size stays between 48 and 64 px. The panel adapts to narrow screens. Check that it clears your mobile navigation. See the [customization reference](https://github.com/tada-zako/TadaAsk/blob/main/docs/visitor-widget-customization.md) for more colors and dimensions.

## Troubleshooting {#troubleshoot}

- **No button appears.** Check that the script URL returns JavaScript in the browser's network panel. Verify the module attribute and the script URL.
- **The panel opens but requests fail.** Compare `location.origin` with the registered site origin. Check that the widget is enabled and both UIDs came from the same snippet.
- **The generated URLs point to localhost.** Set `TADAASK_PUBLIC_URL` in the root `.env` without a trailing slash, rebuild the frontend and copy the new snippet.
- **Answers miss your sources.** Check the visitor model and **Use knowledge base**, then [verify indexing, project links and visibility](./quick-start.md#sources).
