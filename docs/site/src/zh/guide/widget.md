---
description: 注册允许嵌入的站点，复制 TadaAsk 组件代码，调整按钮位置、面板对齐方式和主题。
---

# Widget 指南

把 TadaAsk 加到已有网站，访客就能在当前页面提问。本例把组件装在 **`docs.example.com`**，TadaAsk 服务运行在 **`ask.example.com`**。

开始前，请先[启动服务并配置知识库](./quick-start.md#sources)，确认项目已经选好访客模型。

## 登记站点 {#origin}

在控制台打开目标项目，找到 **挂件部署 → 创建挂件**。填写便于识别的名称，输入站点 Origin，保持启用并保存。

如果访客打开的页面是 `https://docs.example.com/guide/install`，Origin 填 `https://docs.example.com`。保留协议、主机名和非默认端口，去掉路径、查询参数和片段。开发站点 `http://localhost:5173` 需要单独登记。

| 配置 | 本例取值 |
| --- | --- |
| 站点 Origin，访客浏览的站点 | `https://docs.example.com` |
| API 地址，接收问答请求 | `https://ask.example.com/api` |
| 模块脚本，加载组件 | `https://ask.example.com/widget/tada-ask-widget.js` |

## 嵌入代码 {#embed}

在挂件列表中选择 **部署代码**，把生成的两段代码一起放在宿主页面的 `</body>` 之前。多个页面共用布局时，在布局中加载一次即可。

```html
<script type="module" src="https://ask.example.com/widget/tada-ask-widget.js"></script>

<tada-ask-widget
  api-base-url="https://ask.example.com/api"
  project-uid="your-project-uid"
  widget-uid="your-widget-uid"
></tada-ask-widget>
```

用控制台生成的真实地址、项目 UID 和挂件 UID 替换示例值。保留 `type="module"`。UID 用于标识项目和挂件，模型密钥只在控制台配置。

刷新宿主页面，右下角应出现问答按钮。展开面板，问一个已公开资料里有答案的问题，检查返回内容和引用。

## 按钮位置 {#button-position}

问答按钮默认在右下角。<mark>要移到左下角，请将 `launcher-position` 设为 `bottom-left`。</mark>

`panel-align` 单独控制展开后的面板，可选 `left`、`center` 和默认的 `right`。让两者一起靠左时，保留前面的模块脚本，在已有组件上增加下面高亮的两个属性。

```html{5-6}
<tada-ask-widget
  api-base-url="https://ask.example.com/api"
  project-uid="your-project-uid"
  widget-uid="your-widget-uid"
  launcher-position="bottom-left"
  panel-align="left"
></tada-ask-widget>
```

如果按钮遮住网站的返回顶部按钮，可以调整下方示例中的水平和垂直偏移量。

## 标题与主题 {#appearance}

在组件标签上设置 `assistant-title` 修改标题，设置 `placeholder` 修改输入提示，设置 `logo-url` 指定图标地址。

组件使用 Shadow DOM。把以下规则放进宿主网站的样式表，通过公开的 CSS 变量调整外观。

```css
tada-ask-widget {
  --tada-widget-accent: #24d3b6;
  --tada-widget-accent-foreground: #101011;
  --tada-widget-launcher-size: 52px;
  --tada-widget-offset-x: 20px;
  --tada-widget-offset-y: 20px;
}
```

按钮尺寸限制在 48–64 px。窄屏下组件会限制面板宽度，建议在真机上检查按钮与底部导航是否重叠。更多配色和尺寸变量见[完整定制参考](https://github.com/tada-zako/TadaAsk/blob/main/docs/visitor-widget-customization.zh.md)。

## 排查接入问题 {#troubleshoot}

- **没有按钮**。在浏览器网络面板检查脚本能否加载，以及返回的内容是否为 JavaScript。核对模块属性，避免把脚本 URL 写成 API 地址。
- **能打开但请求被拒绝**。核对当前页面的 `location.origin`、挂件的启用状态，以及两个 UID 是否来自同一份部署代码。
- **生成的地址仍是 localhost**。在项目根目录的 `.env` 里修改 `TADAASK_PUBLIC_URL`，去掉末尾斜杠，重新构建前端并复制新代码。
- **回答找不到资料**。检查访客模型和“使用知识库”开关，再确认[索引、关联和公开状态](./quick-start.md#sources)。
