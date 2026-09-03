/**
 * UIManager - 工具记录面板模块（mixins）
 * 通过 Object.assign 挂载到 UIManager.prototype
 */
export const toolRecordMixin = {
    /**
     * 增量同步工具记录列表（按 chat 隔离）
     */
    syncToolRecords(records) {
        const list = document.getElementById('tool-records-list');
        if (!list) return;

        if (!records || records.length === 0) {
            list.innerHTML = '<div class="tool-empty-state">暂无工具调用记录</div>';
            this._renderedToolEls.clear();
            return;
        }

        // 移除空状态提示
        const emptyState = list.querySelector('.tool-empty-state');
        if (emptyState) emptyState.remove();

        const seen = new Set();
        for (const record of records) {
            seen.add(record.id);
            let card = this._renderedToolEls.get(record.id);
            if (!card) {
                card = this.buildToolRecordDom(record);
                this._renderedToolEls.set(record.id, card);
                list.appendChild(card);
            }
            this.updateToolRecordDom(card, record);
        }
        // 删除多余卡片
        for (const [id, card] of this._renderedToolEls) {
            if (!seen.has(id)) {
                card.remove();
                this._renderedToolEls.delete(id);
            }
        }

        list.scrollTop = list.scrollHeight;
    },

    /**
     * 构建工具记录卡片 DOM
     */
    buildToolRecordDom(record) {
        const card = document.createElement('div');
        card.className = 'tool-card';

        const typeTag = this.getToolTypeTag(record.name);
        const inputTable = this.formatToolInput(record.name, record.args);
        const fileResultHtml = ['write', 'edit'].includes(record.name)
            ? this.formatWriteFileResult(record.name, record.args) : '';

        let html = `<div class="tool-card-header">${this.escapeHtml(record.name)}<span class="tool-tag">${typeTag}</span></div>`;
        html += inputTable;
        html += fileResultHtml;
        html += `<button class="tool-result-btn">执行中...</button>`;

        card.innerHTML = html;
        card._toolName = record.name;
        card._toolArgs = record.args;
        card._thinkingContent = record.thinking || '';
        card._outputContent = record.content || '';
        card._resultContent = record.result || '';

        card.addEventListener('click', () => this.showToolDetail(card));
        return card;
    },

    /**
     * 更新工具记录卡片（结果状态）
     */
    updateToolRecordDom(card, record) {
        card._resultContent = record.result || '';
        const btn = card.querySelector('.tool-result-btn');
        if (!btn) return;
        const hasResult = !!(record.result && record.result.length > 0);

        if (!this.shouldShowToolOutput(record.name)) {
            btn.textContent = hasResult ? '已完成' : '执行中...';
            btn.disabled = true;
            btn.style.opacity = hasResult ? '0.5' : '0.7';
        } else {
            btn.disabled = !hasResult;
            btn.textContent = hasResult ? '[ 查看输出结果 ]' : '执行中...';
        }
    },

    /**
     * 清空工具记录面板
     */
    clearToolRecords() {
        const list = document.getElementById('tool-records-list');
        if (list) {
            list.innerHTML = '<div class="tool-empty-state">暂无工具调用记录</div>';
        }
    },
    
    /**
     * 获取工具类型标签（读文件/写文件/搜索等）
     */
    getToolTypeTag(toolName) {
        const readTools = ['read'];
        const writeTools = ['write', 'edit'];
        const searchTools = ['glob', 'grep'];
        const webTools = ['web_search', 'web_browse', 'selenium_browse'];
        const cmdTools = ['bash'];
        const taskTools = ['todolist'];

        if (readTools.includes(toolName)) return '读文件';
        if (writeTools.includes(toolName)) return '写文件';
        if (searchTools.includes(toolName)) return '搜索';
        if (webTools.includes(toolName)) return '网络';
        if (cmdTools.includes(toolName)) return '命令';
        if (taskTools.includes(toolName)) return '任务';
        return '工具';
    },

    /**
     * 判断工具输出是否应该显示在弹窗中
     */
    shouldShowToolOutput(toolName) {
        const showTools = ['read', 'glob', 'grep', 'web_search', 'web_browse', 'selenium_browse', 'bash'];
        return showTools.includes(toolName);
    },
    
    /**
     * 格式化工具输入参数为表格 HTML
     */
    formatToolInput(toolName, args) {
        try {
            let params = {};
            if (typeof args === 'string') {
                params = JSON.parse(args);
            } else {
                params = args || {};
            }
            
            // 根据工具类型美化参数名
            const labelMap = {
                file_path: '文件路径',
                path: '路径',
                start_line: '起始行',
                end_line: '结束行',
                content: '内容',
                old_text: '旧文本',
                new_text: '新文本',
                edits: '编辑',
                pattern: '匹配模式',
                file_pattern: '文件模式',
                directory: '目录',
                case_sensitive: '区分大小写',
                max_results: '最大结果数',
                query: '查询',
                url: '网址',
                max_length: '最大长度',
                command: '命令',
                working_dir: '工作目录',
                action: '操作',
                title: '标题',
                priority: '优先级',
                description: '描述',
                task_id: '任务ID',
            };
            
            let rows = '';
            for (const [key, value] of Object.entries(params)) {
                const label = labelMap[key] || key;
                let displayValue;
                if (typeof value === 'string') {
                    // 截断过长的内容
                    displayValue = value.length > 200 ? value.slice(0, 200) + '...' : value;
                } else if (Array.isArray(value)) {
                    displayValue = JSON.stringify(value, null, 0);
                    if (displayValue.length > 200) {
                        displayValue = displayValue.slice(0, 200) + '...';
                    }
                } else {
                    displayValue = String(value);
                }
                rows += `<tr><td class="param-name">${this.escapeHtml(label)}</td><td class="param-value">${this.escapeHtml(displayValue)}</td></tr>`;
            }
            
            if (!rows) return '';
            return `<table class="tool-input-table">${rows}</table>`;
        } catch (e) {
            // 解析失败，回退到原始字符串
            return `<table class="tool-input-table"><tr><td class="param-value">${this.escapeHtml(String(args))}</td></tr></table>`;
        }
    },
    
    /**
     * 为写文件/编辑文件提取文件路径显示
     */
    formatWriteFileResult(toolName, args) {
        try {
            const params = typeof args === 'string' ? JSON.parse(args) : args;
            const filePath = params.file_path || params.path || '';
            if (filePath) {
                return `<span style="font-size:11px; color:rgba(0,0,0,0.5); padding:4px 8px; display:block;">${this.escapeHtml(filePath)}</span>`;
            }
        } catch (e) {}
        return '';
    },
    
    /**
     * 添加工具调用记录到侧边栏
     */
    addToolRecord(name, args, thinkingContent = '', outputContent = '') {
        const list = document.getElementById('tool-records-list');
        if (!list) return null;
        
        // 移除空状态提示
        const emptyState = list.querySelector('.tool-empty-state');
        if (emptyState) emptyState.remove();
        
        const card = document.createElement('div');
        card.className = 'tool-card';
        
        const typeTag = this.getToolTypeTag(name);
        const inputTable = this.formatToolInput(name, args);
        const fileResultHtml = ['write', 'edit'].includes(name) ? this.formatWriteFileResult(name, args) : '';
        
        let html = `<div class="tool-card-header">${this.escapeHtml(name)}<span class="tool-tag">${typeTag}</span></div>`;
        html += inputTable;
        html += fileResultHtml;
        html += `<button class="tool-result-btn" disabled>执行中...</button>`;
        
        card.innerHTML = html;
        card._toolName = name;
        card._toolArgs = args;
        card._thinkingContent = thinkingContent;
        card._outputContent = outputContent;
        card._resultContent = '';
        
        // 点击卡片显示详情弹窗
        card.addEventListener('click', () => {
            this.showToolDetail(card);
        });
        
        list.appendChild(card);
        
        // 滚动到底部
        list.scrollTop = list.scrollHeight;
        
        return card;
    },
    
    /**
     * 更新工具调用结果
     */
    updateToolResult(card, content) {
        if (!card) return;
        
        const btn = card.querySelector('.tool-result-btn');
        card._resultContent = content;
        
        const toolName = card._toolName;
        
        if (!this.shouldShowToolOutput(toolName)) {
            // 写文件/编辑文件等：不显示弹窗按钮，只显示完成状态
            if (btn) {
                btn.textContent = '已完成';
                btn.disabled = true;
                btn.style.opacity = '0.5';
            }
        } else {
            // 读文件/搜索/网页分析：显示查看按钮
            if (btn) {
                btn.disabled = false;
                btn.textContent = '[ 查看输出结果 ]';
            }
        }
    },
    
    /**
     * 弹窗显示工具调用详情（思考 + 参数 + 结果）
     */
    showToolDetail(card) {
        const modal = document.getElementById('tool-output-modal');
        const title = document.getElementById('tool-modal-title');
        const body = document.getElementById('tool-modal-body');
        
        if (!modal || !title || !body) return;
        
        title.textContent = `[ ${card._toolName} ] 调用详情`;
        
        let html = '';
        
        // 1. 思考过程
        if (card._thinkingContent) {
            html += `<details class="tool-detail-section" open>
                <summary class="tool-detail-summary">💭 思考过程</summary>
                <div class="tool-detail-content">${this.renderMarkdown(card._thinkingContent)}</div>
            </details>`;
        }
        
        // 2. AI输出内容（调用工具前的文本回复）
        if (card._outputContent) {
            html += `<details class="tool-detail-section" open>
                <summary class="tool-detail-summary">💬 AI输出</summary>
                <div class="tool-detail-content">${this.renderMarkdown(card._outputContent)}</div>
            </details>`;
        }
        
        // 3. 工具参数
        const inputTable = this.formatToolInput(card._toolName, card._toolArgs);
        if (inputTable) {
            html += `<details class="tool-detail-section" open>
                <summary class="tool-detail-summary">🔧 工具参数</summary>
                <div class="tool-detail-content">${inputTable}</div>
            </details>`;
        }
        
        // 4. 工具执行结果
        if (card._resultContent) {
            html += `<details class="tool-detail-section" open>
                <summary class="tool-detail-summary">📤 执行结果</summary>
                <pre class="tool-detail-result">${this.escapeHtml(card._resultContent)}</pre>
            </details>`;
        } else {
            html += `<details class="tool-detail-section" open>
                <summary class="tool-detail-summary">📤 执行结果</summary>
                <div class="tool-detail-content" style="opacity:0.5;">(无结果)</div>
            </details>`;
        }
        
        body.innerHTML = html;
        modal.style.display = 'flex';
    }
};
