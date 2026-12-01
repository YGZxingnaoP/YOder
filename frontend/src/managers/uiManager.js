/**
 * UI管理器 - 主入口
 *
 * 模块化说明（每个文件不超过 800 行）：
 *  - uiManager.js        构造 + 通用渲染工具（主骨架）
 *  - uiMixins/messages.js      消息渲染
 *  - uiMixins/toolRecords.js   工具记录面板
 *  - uiMixins/settings.js      设置弹窗（全局/对话/网络/浏览器）
 *  - uiMixins/toolbox.js       工具箱 / 记忆面板 / TODOLIST
 *  - uiMixins/confirm.js       工具执行确认弹窗
 */
import { marked } from 'marked';
import { markedHighlight } from 'marked-highlight';
import hljs from 'highlight.js';
import { messageMixin } from './uiMixins/messages.js';
import { toolRecordMixin } from './uiMixins/toolRecords.js';
import { settingsMixin } from './uiMixins/settings.js';
import { toolboxMixin } from './uiMixins/toolbox.js';
import { confirmMixin } from './uiMixins/confirm.js';

export class UIManager {
    constructor(configManager) {
        this.configManager = configManager;
        this.toolStates = {}; // 工具开关状态 { toolId: true/false }
        this.toolsLoaded = false;
        // 数据驱动的 DOM 映射：msgId/recordId -> DOM（增量更新用）
        this._renderedMessageEls = new Map();
        this._renderedToolEls = new Map();
        // 工具确认弹窗（按对话归属：chatId -> {req, resolve}；页面同时只展示激活对话的确认）
        this._confirmQueue = new Map();
        this._confirmOverlay = null;
        this._confirmActiveChatId = null;
        this.setupMarked();
    }

    /**
     * 轻量 HTML 消毒：移除脚本/内联事件/危险协议（保留 markdown 产生的代码块与链接）
     */
    sanitizeHtml(html) {
        const tpl = document.createElement('template');
        tpl.innerHTML = html || '';
        tpl.content.querySelectorAll('script,style,iframe,object,embed,link,meta,form,svg').forEach(n => n.remove());
        tpl.content.querySelectorAll('*').forEach(el => {
            for (const attr of Array.from(el.attributes)) {
                const name = attr.name.toLowerCase();
                const val = attr.value.trim().toLowerCase();
                if (name.startsWith('on') || (name === 'href' && val.startsWith('javascript:'))
                    || (name === 'src' && val.startsWith('javascript:'))) {
                    el.removeAttribute(attr.name);
                }
            }
        });
        return tpl.innerHTML;
    }

    /** 渲染 markdown 并消毒 */
    renderMarkdown(text) {
        return this.sanitizeHtml(marked(text || ''));
    }
    
    setupMarked() {
        marked.use(markedHighlight({
            langPrefix: 'hljs language-',
            highlight(code, lang) {
                if (lang && hljs.getLanguage(lang)) {
                    return hljs.highlight(code, { language: lang }).value;
                }
                return hljs.highlightAuto(code).value;
            }
        }));
        
        marked.setOptions({
            breaks: true,
            gfm: true
        });
    }
    
    /**
     * 仅当用户贴近底部时才自动滚动到底部。
     * 避免流式生成时强制回底，导致用户无法向上翻阅历史。
     */
    scrollToBottomIfNear() {
        const container = document.getElementById('messages-container');
        if (!container) return;
        const distanceFromBottom = container.scrollHeight - container.scrollTop - container.clientHeight;
        if (distanceFromBottom < 40) {
            container.scrollTop = container.scrollHeight;
        }
    }
    
    /**
     * 为代码块添加复制按钮（幂等）
     */
    _addCopyButtons(container) {
        container.querySelectorAll('pre').forEach(pre => {
            if (pre.querySelector('.copy-btn')) return;
            const copyBtn = document.createElement('button');
            copyBtn.className = 'glass-btn copy-btn';
            copyBtn.textContent = '复制';
            copyBtn.onclick = () => {
                const code = pre.querySelector('code')?.textContent || '';
                navigator.clipboard.writeText(code);
                copyBtn.textContent = '已复制';
                setTimeout(() => copyBtn.textContent = '复制', 2000);
            };
            pre.appendChild(copyBtn);
        });
    }

    /**
     * HTML转义工具
     */
    escapeHtml(str) {
        const div = document.createElement('div');
        div.textContent = str == null ? '' : String(str);
        return div.innerHTML;
    }

    /** 属性值转义（引号也必须转义，escapeHtml 不处理引号） */
    escapeAttr(str) {
        return String(str == null ? '' : str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }
}

// 按功能域合并各类方法到原型（保持类 API 不变，方便拆分大文件）
Object.assign(UIManager.prototype, messageMixin, toolRecordMixin, settingsMixin, toolboxMixin, confirmMixin);
