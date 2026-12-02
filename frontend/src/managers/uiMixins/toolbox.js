/**
 * UIManager - 工具箱 / 记忆 / TODOLIST 模块（mixins）
 * 通过 Object.assign 挂载到 UIManager.prototype
 */
export const toolboxMixin = {
    // ═══════════════════════════════════════════
    // 工具箱（带开关，同步后端）
    // ═══════════════════════════════════════════
    
    /**
     * 工具列表配置（id = 后端真实工具名，名称, 描述）
     */
    getToolConfig() {
        return [
            {
                section: '文件操作',
                tools: [
                    { id: 'read', name: '读取文件', desc: '读取指定路径的文件内容' },
                    { id: 'view_image', name: '查看图片', desc: '把工作区图片加载到视觉上下文' },
                    { id: 'write', name: '写入文件', desc: '将内容写入指定文件' },
                    { id: 'edit', name: '编辑文件', desc: '对文件进行查找替换编辑' },
                ]
            },
            {
                section: '代码分析',
                tools: [
                    { id: 'glob', name: '全局搜索', desc: '在项目中按文件名模式搜索' },
                    { id: 'grep', name: '正则匹配', desc: '使用正则表达式搜索文件内容' },
                ]
            },
            {
                section: '网络工具',
                tools: [
                    { id: 'web_search', name: '联网搜索', desc: '搜索互联网获取最新信息' },
                    { id: 'web_browse', name: '网页分析', desc: '提取网页正文进行分析' },
                    { id: 'selenium_browse', name: '动态网页', desc: '渲染 JS 的动态网页分析' },
                ]
            },
            {
                section: '执行与任务',
                tools: [
                    { id: 'bash', name: '命令执行（cmd）', desc: '在允许白名单内执行 cmd 命令（危险操作需确认）' },
                    { id: 'powershell', name: 'PowerShell', desc: '执行 PowerShell 命令（只读命令免确认）' },
                    { id: 'todolist', name: '任务规划', desc: 'TODOLIST 任务列表管理' },
                    { id: 'edge_check', name: '浏览器检测', desc: '检测 Edge/WebDriver 环境' },
                ]
            }
        ];
    },
    
    /**
     * 从后端加载工具状态并渲染工具箱
     */
    async loadAndRenderToolbox(body) {
        body.innerHTML = '<div class="settings-form"><p>加载工具状态中...</p></div>';
        
        try {
            const response = await fetch('/api/tools');
            const data = await response.json();
            
            // 从后端同步工具状态到前端
            for (const tool of data.tools) {
                this.toolStates[tool.name] = tool.enabled;
            }
            this.toolsLoaded = true;
        } catch (error) {
            console.error('加载工具状态失败:', error);
        }
        
        body.innerHTML = this.renderToolbox();
        this.bindToolboxToggles();
    },
    
    renderToolbox() {
        const config = this.getToolConfig();
        const sections = config.map(section => {
            const toolItems = section.tools.map(tool => {
                const isActive = this.toolStates[tool.id] !== false; // 默认开启
                return `
                    <div class="tool-item">
                        <span class="tool-name">${tool.name}</span>
                        <span class="tool-desc">${tool.desc}</span>
                        <div class="tool-toggle ${isActive ? 'active' : ''}" data-tool-id="${tool.id}"></div>
                    </div>
                `;
            }).join('');
            
            return `
                <div class="tool-section">
                    <h3>${section.section}</h3>
                    <div class="tool-list">${toolItems}</div>
                </div>
            `;
        }).join('');
        
        return `<div class="settings-form">${sections}</div>`;
    },
    
    /**
     * 绑定工具箱开关事件 — 同步到后端 API
     */
    bindToolboxToggles() {
        document.querySelectorAll('.tool-toggle').forEach(toggle => {
            toggle.addEventListener('click', async () => {
                const toolId = toggle.dataset.toolId;
                const wasActive = toggle.classList.contains('active');
                
                // 先更新 UI（乐观更新）
                toggle.classList.toggle('active');
                const isActive = !wasActive;
                this.toolStates[toolId] = isActive;
                
                // 同步到后端
                try {
                    const response = await fetch(`/api/tools/${toolId}/toggle`, {
                        method: 'POST'
                    });
                    const result = await response.json();
                    console.log(`工具 ${toolId} → ${result.enabled ? '已启用' : '已禁用'}`);
                    
                    // 如果后端返回的状态不一致，修正 UI
                    if (result.enabled !== isActive) {
                        toggle.classList.toggle('active');
                        this.toolStates[toolId] = result.enabled;
                    }
                } catch (error) {
                    console.error(`切换工具 ${toolId} 失败:`, error);
                    // 回滚 UI
                    toggle.classList.toggle('active');
                    this.toolStates[toolId] = wasActive;
                }
            });
        });
    },
    
    /**
     * 检查工具是否启用
     */
    isToolEnabled(toolId) {
        return this.toolStates[toolId] !== false;
    },
    
    // ═══════════════════════════════════════════
    // 记忆概括面板
    // ═══════════════════════════════════════════
    
    renderMemoryPanel(data) {
        const panel = document.getElementById('summary-panel');
        if (!data || !data.total_rounds) {
            panel.innerHTML = '<div class="empty-state"><span>💭</span><p>暂无对话</p></div>';
            return;
        }
        
        let html = '';
        
        // 控制区
        html += '<div class="memory-controls">';
        html += `<div class="memory-toggle-row">
            <label><input type="checkbox" id="memory-enabled-toggle" ${data.enabled ? 'checked' : ''}> 启用记忆概括</label>
        </div>`;
        html += `<div class="memory-info-row">
            <span>总轮数: <b>${data.total_rounds}</b></span>
            <span>已概括: <b>${data.marker}</b></span>
            <span>未概括: <b>${data.unsummarized_rounds}</b></span>
        </div>`;
        html += `<div class="memory-chars-row">
            <label>字数上限: <input type="number" id="memory-max-chars" value="${data.max_summary_chars}" min="500" max="10000" step="500" style="width:80px;"></label>
            <button id="memory-save-config-btn" class="glass-btn" style="padding:4px 12px; font-size:12px;">保存配置</button>
        </div>`;
        html += `<button id="memory-summarize-btn" class="glass-btn memory-summarize-btn" ${!data.enabled || data.unsummarized_rounds <= 0 ? 'disabled' : ''}>
            ${data.unsummarized_rounds > 0 ? `✍ 开始概括 (${data.unsummarized_rounds}轮)` : '无需概括'}
        </button>`;
        html += '<div id="memory-loading" style="display:none; text-align:center; padding:8px; color:rgba(100,150,255,0.9);">⚙ AI正在概括中，请稍候...</div>';
        html += '</div>';
        
        // 概括列表
        const summaries = data.summaries || [];
        if (summaries.length === 0) {
            html += '<div class="empty-state" style="padding:20px;"><span style="font-size:32px;">💭</span><p>暂无概括</p><small>点击“开始概括”手动生成</small></div>';
        } else {
            html += summaries.map((s, i) => `
                <div class="memory-card">
                    <div class="memory-index">概括 #${i + 1} (轮次 ${s.round_start}–${s.round_end})</div>
                    <div style="white-space:pre-wrap;">${this.escapeHtml(s.content || '')}</div>
                </div>
            `).join('');
        }
        
        panel.innerHTML = html;
        
        // 绑定事件
        this.bindMemoryPanelEvents(data);
    },
    
    bindMemoryPanelEvents(data) {
        const chatId = window.app?.chatManager?.currentChatId;
        if (!chatId) return;
        
        // 保存配置
        const saveConfigBtn = document.getElementById('memory-save-config-btn');
        if (saveConfigBtn) {
            saveConfigBtn.addEventListener('click', async () => {
                const enabled = document.getElementById('memory-enabled-toggle').checked;
                const maxChars = parseInt(document.getElementById('memory-max-chars').value) || 2000;
                try {
                    await fetch(`/api/chats/${chatId}/memory-config`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ enabled, max_summary_chars: maxChars })
                    });
                    saveConfigBtn.textContent = '已保存 ✓';
                    setTimeout(() => saveConfigBtn.textContent = '保存配置', 2000);
                    // 刷新面板
                    if (window.app) window.app.loadMemory(chatId);
                } catch (e) {
                    console.error('保存记忆配置失败:', e);
                }
            });
        }
        
        // 开始概括
        const summarizeBtn = document.getElementById('memory-summarize-btn');
        if (summarizeBtn) {
            summarizeBtn.addEventListener('click', async () => {
                const maxChars = parseInt(document.getElementById('memory-max-chars').value) || 2000;
                const loadingDiv = document.getElementById('memory-loading');
                summarizeBtn.disabled = true;
                loadingDiv.style.display = 'block';
                
                try {
                    const response = await fetch(`/api/chats/${chatId}/summarize`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ chat_id: chatId, max_chars: maxChars })
                    });
                    if (response.ok) {
                        // 刷新面板
                        if (window.app) window.app.loadMemory(chatId);
                    } else {
                        const err = await response.json();
                        alert(err.detail || '概括失败');
                    }
                } catch (e) {
                    console.error('概括失败:', e);
                    alert('概括失败: ' + e.message);
                } finally {
                    summarizeBtn.disabled = false;
                    loadingDiv.style.display = 'none';
                }
            });
        }
        
        // 启用开关切换时自动保存
        const enabledToggle = document.getElementById('memory-enabled-toggle');
        if (enabledToggle) {
            enabledToggle.addEventListener('change', () => {
                const maxChars = parseInt(document.getElementById('memory-max-chars').value) || 2000;
                fetch(`/api/chats/${chatId}/memory-config`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ enabled: enabledToggle.checked, max_summary_chars: maxChars })
                });
                // 更新概括按钮状态
                const sumBtn = document.getElementById('memory-summarize-btn');
                if (sumBtn) {
                    sumBtn.disabled = !enabledToggle.checked || data.unsummarized_rounds <= 0;
                }
            });
        }
    },
    
    // ═══════════════════════════════════════════
    // TODOLIST
    // ═══════════════════════════════════════════
    
    showTodolist(tasks) {
        const panel = document.getElementById('todolist-panel');
        const itemsDiv = document.getElementById('todolist-items');
        const progressSpan = document.getElementById('todolist-progress');

        tasks = Array.isArray(tasks) ? tasks : [];
        if (tasks.length === 0) {
            panel.style.display = 'none';
            return;
        }

        panel.style.display = 'block';
        this._bindTodolistToggle(panel);

        // 尊重用户上次的收起状态；默认展开（内存优先，避免隐私模式下反复翻转）
        if (typeof this._todolistCollapsed !== 'boolean') {
            try {
                this._todolistCollapsed = localStorage.getItem('todolistCollapsed') === '1';
            } catch (_e) {
                this._todolistCollapsed = false; // 隐私模式
            }
        }
        this._applyTodolistCollapsed(panel, this._todolistCollapsed);

        const completed = tasks.filter(t => t.status === 'completed').length;
        progressSpan.textContent = `${completed}/${tasks.length}`;

        itemsDiv.innerHTML = tasks.map(task => `
            <div class="todolist-item ${this.escapeAttr(task.status || '')}">
                <div class="status-icon"></div>
                <div class="task-content">
                    <div class="task-title">${this.escapeHtml(task.title || '')}</div>
                    ${task.description ? `<div class="task-desc">${this.escapeHtml(task.description)}</div>` : ''}
                </div>
            </div>
        `).join('');
    },

    _bindTodolistToggle(panel) {
        if (!panel || panel._todolistToggleBound) return;
        const header = panel.querySelector('.panel-header');
        const toggle = () => this.toggleTodolist();

        if (header) {
            header.addEventListener('click', (e) => {
                // 按钮自己处理，避免一次点击切换两次
                if (e.target.closest('.todolist-toggle')) return;
                toggle();
            });
            header.addEventListener('keydown', (e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    toggle();
                }
            });
        }

        const btn = panel.querySelector('#todolist-toggle');
        if (btn) {
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                e.stopPropagation();
                toggle();
            });
        }
        panel._todolistToggleBound = true;
    },

    toggleTodolist() {
        const panel = document.getElementById('todolist-panel');
        if (!panel) return;
        const collapsed = !panel.classList.contains('collapsed');
        this._todolistCollapsed = collapsed;
        this._applyTodolistCollapsed(panel, collapsed);
        try {
            localStorage.setItem('todolistCollapsed', collapsed ? '1' : '0');
        } catch (_e) { /* 隐私模式 */ }
    },

    _applyTodolistCollapsed(panel, collapsed) {
        if (!panel) return;
        const isCollapsed = !!collapsed;
        panel.classList.toggle('collapsed', isCollapsed);

        const header = panel.querySelector('.panel-header');
        if (header) {
            header.setAttribute('aria-expanded', String(!isCollapsed));
            header.title = isCollapsed ? '点击展开任务列表' : '点击收起任务列表';
        }

        const btn = panel.querySelector('#todolist-toggle');
        if (btn) {
            btn.textContent = isCollapsed ? '▸' : '▾';
            btn.setAttribute('aria-expanded', String(!isCollapsed));
            btn.title = isCollapsed ? '展开任务列表' : '收起任务列表';
        }
    }
};
