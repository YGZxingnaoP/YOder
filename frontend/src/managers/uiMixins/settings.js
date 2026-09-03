/**
 * UIManager - 设置弹窗模块（mixins）
 * 通过 Object.assign 挂载到 UIManager.prototype
 */
export const settingsMixin = {
    showSettingsModal(type) {
        const modal = document.getElementById('settings-modal');
        const title = document.getElementById('modal-title');
        const body = document.getElementById('modal-body');
        
        switch (type) {
            case 'global':
                title.textContent = '全局设置';
                body.innerHTML = this.renderGlobalSettings();
                this.bindGlobalSettingsEvents();
                break;
            case 'chat':
                title.textContent = '对话设置';
                body.innerHTML = this.renderChatSettings();
                this.bindChatSettingsEvents();
                break;
            case 'web_search':
                title.textContent = '联网搜索设置';
                body.innerHTML = this.renderWebSearchSettings();
                break;
            case 'web_browse':
                title.textContent = '网页分析设置';
                body.innerHTML = this.renderWebBrowseSettings();
                this.bindWebBrowseEvents();
                break;
            case 'toolbox':
                title.textContent = '工具箱';
                // 异步加载工具状态后渲染
                this.loadAndRenderToolbox(body);
                break;
        }
        
        modal.style.display = 'flex';
    },
    
    // ═══════════════════════════════════════════
    // 全局设置
    // ═══════════════════════════════════════════
    
    renderGlobalSettings() {
        const currentPlatform = this.configManager.get('platform') || '阿里';
        const platforms = ['阿里', 'DeepSeek', '智谱', 'Kimi'];
        
        // 所有平台的API Key输入框
        const apiKeysHtml = platforms.map(p => {
            const key = this.configManager.getApiKey(p);
            const isCurrent = (p === currentPlatform);
            return `
                <div class="form-group" style="${isCurrent ? '' : 'opacity: 0.6;'}">
                    <label>${p} API Key ${isCurrent ? '（当前）' : ''}</label>
                    <input type="password" class="api-key-input" data-platform="${p}" value="${key}" placeholder="输入 ${p} 平台的 API Key">
                </div>
            `;
        }).join('');
        
        return `
            <div class="settings-form">
                <div class="form-group">
                    <label>当前使用平台</label>
                    <select id="global-platform-select">
                        ${platforms.map(p => `<option value="${p}" ${p === currentPlatform ? 'selected' : ''}>${p}</option>`).join('')}
                    </select>
                </div>
                ${apiKeysHtml}
                <div class="form-group">
                    <label>模型</label>
                    <input type="text" id="global-model-input" value="${this.configManager.get('model') || ''}" placeholder="如 qwen-max, deepseek-chat">
                </div>
                <div class="form-group">
                    <label>Max Tokens</label>
                    <input type="number" id="global-max-tokens-input" value="${this.configManager.get('max_tokens') || 65536}">
                </div>
                <div class="form-group">
                    <label>Temperature: <span id="global-temp-value">${this.configManager.get('temperature') || 0.7}</span></label>
                    <input type="range" id="global-temperature-input" min="0" max="2" step="0.1" value="${this.configManager.get('temperature') || 0.7}">
                </div>
                <div class="form-group">
                    <label>思考深度</label>
                    <select id="global-thinking-level">
                        <option value="low" ${this.configManager.get('thinking_level') === 'low' ? 'selected' : ''}>低 - 快速响应</option>
                        <option value="medium" ${this.configManager.get('thinking_level') === 'medium' ? 'selected' : ''}>中 - 平衡</option>
                        <option value="high" ${(!this.configManager.get('thinking_level') || this.configManager.get('thinking_level') === 'high') ? 'selected' : ''}>高 - 深度思考</option>
                    </select>
                </div>
                <div class="form-group">
                    <label>Agent模式</label>
                    <select id="global-agent-mode">
                        <option value="code" ${this.configManager.get('agent_mode') === 'code' ? 'selected' : ''}>代码模式</option>
                        <option value="article" ${this.configManager.get('agent_mode') === 'article' ? 'selected' : ''}>文章模式</option>
                        <option value="rp" ${this.configManager.get('agent_mode') === 'rp' ? 'selected' : ''}>RP模式</option>
                    </select>
                </div>
                <button class="glass-btn" id="global-save-btn">保存全局设置</button>
            </div>
        `;
    },
    
    bindGlobalSettingsEvents() {
        // 平台切换 → 高亮当前平台的API Key区域
        const platformSelect = document.getElementById('global-platform-select');
        if (platformSelect) {
            platformSelect.addEventListener('change', () => {
                const p = platformSelect.value;
                document.querySelectorAll('.api-key-input').forEach(input => {
                    const group = input.closest('.form-group');
                    if (input.dataset.platform === p) {
                        group.style.opacity = '1';
                        // 更新"当前"标记
                        group.querySelector('label').innerHTML = `${input.dataset.platform} API Key（当前）`;
                    } else {
                        group.style.opacity = '0.6';
                        group.querySelector('label').innerHTML = `${input.dataset.platform} API Key`;
                    }
                });
            });
        }
        
        // 温度滑块实时更新
        const tempInput = document.getElementById('global-temperature-input');
        const tempValue = document.getElementById('global-temp-value');
        if (tempInput && tempValue) {
            tempInput.addEventListener('input', () => {
                tempValue.textContent = tempInput.value;
            });
        }
        
        // 保存按钮
        const saveBtn = document.getElementById('global-save-btn');
        if (saveBtn) {
            saveBtn.addEventListener('click', () => {
                const platform = platformSelect.value;
                // 收集所有平台的API Key
                document.querySelectorAll('.api-key-input').forEach(input => {
                    this.configManager.setApiKey(input.dataset.platform, input.value);
                });
                this.configManager.config.platform = platform;
                this.configManager.config.model = document.getElementById('global-model-input').value;
                this.configManager.config.max_tokens = parseInt(document.getElementById('global-max-tokens-input').value) || 65536;
                this.configManager.config.temperature = parseFloat(document.getElementById('global-temperature-input').value) || 0.7;
                this.configManager.config.thinking_level = document.getElementById('global-thinking-level').value;
                this.configManager.config.agent_mode = document.getElementById('global-agent-mode').value;
                // 一次性保存
                this.configManager.saveConfig();
                saveBtn.textContent = '已保存 ✓';
                setTimeout(() => saveBtn.textContent = '保存全局设置', 2000);
            });
        }
    },
    
    // ═══════════════════════════════════════════
    // 对话设置（支持独立绑定模型）
    // ═══════════════════════════════════════════
    
    renderChatSettings() {
        const hasChat = !!window.app?.chatManager?.currentChatId;
        return `
            <div class="settings-form">
                <div class="form-group">
                    <label>记忆轮数</label>
                    <input type="number" id="chat-memory-rounds-input" value="${this.configManager.get('memory_rounds') || 50}">
                    <small>保留最近N轮对话作为上下文</small>
                </div>
                <div class="form-group">
                    <label>
                        <input type="checkbox" id="chat-tools-enabled" ${(this.configManager.get('tools_enabled') ? 'checked' : '')}>
                        启用工具调用
                    </label>
                </div>
                <div class="form-group">
                    <label>自定义系统提示词</label>
                    <textarea id="chat-system-prompt-input" rows="4" placeholder="为该对话设置自定义指令（会追加到基础提示词之后，可留空）"></textarea>
                    <small>此设置绑定到当前对话，仅对该对话生效</small>
                </div>
                <hr style="border: none; border-top: 1px solid rgba(0,0,0,0.1); margin: 8px 0;">
                <div class="form-group">
                    <label>
                        <input type="checkbox" id="chat-per-config-enabled">
                        为此对话绑定独立模型
                    </label>
                    <small>开启后此对话将使用独立的平台/模型配置，保存在对话记录中</small>
                </div>
                <div id="chat-per-config-section" style="display: none;">
                    <div class="form-group">
                        <label>平台</label>
                        <select id="chat-platform-select">
                            <option value="阿里">阿里</option>
                            <option value="DeepSeek">DeepSeek</option>
                            <option value="智谱">智谱</option>
                            <option value="Kimi">Kimi</option>
                        </select>
                    </div>
                    <div class="form-group">
                        <label>模型</label>
                        <input type="text" id="chat-model-input" placeholder="如 qwen-max, deepseek-chat">
                    </div>
                    <div class="form-group">
                        <label>Max Tokens</label>
                        <input type="number" id="chat-max-tokens-input" value="65536">
                    </div>
                    <div class="form-group">
                        <label>Temperature: <span id="chat-temp-value">0.7</span></label>
                        <input type="range" id="chat-temperature-input" min="0" max="2" step="0.1" value="0.7">
                    </div>
                    <div class="form-group">
                        <label>思考深度</label>
                        <select id="chat-thinking-level">
                            <option value="low">低 - 快速响应</option>
                            <option value="medium">中 - 平衡</option>
                            <option value="high" selected>高 - 深度思考</option>
                        </select>
                    </div>
                    <div class="form-group">
                        <label>Agent模式</label>
                        <select id="chat-agent-mode">
                            <option value="code">代码模式</option>
                            <option value="article">文章模式</option>
                            <option value="rp">RP模式</option>
                        </select>
                    </div>
                </div>
                <button class="glass-btn" id="chat-save-btn" ${!hasChat ? 'disabled' : ''}>保存对话设置</button>
                ${!hasChat ? '<small>请先新建对话</small>' : ''}
            </div>
        `;
    },
    
    async bindChatSettingsEvents() {
        const chatId = window.app?.chatManager?.currentChatId;
        const perConfigCheckbox = document.getElementById('chat-per-config-enabled');
        const perConfigSection = document.getElementById('chat-per-config-section');
        
        // 加载已有的对话级配置
        if (chatId) {
            try {
                const chatConfig = await this.configManager.loadChatConfig(chatId);
                if (chatConfig && Object.keys(chatConfig).length > 0) {
                    perConfigCheckbox.checked = true;
                    perConfigSection.style.display = 'block';
                    
                    if (chatConfig.platform) {
                        document.getElementById('chat-platform-select').value = chatConfig.platform;
                    }
                    if (chatConfig.model) {
                        document.getElementById('chat-model-input').value = chatConfig.model;
                    }
                    if (chatConfig.max_tokens) {
                        document.getElementById('chat-max-tokens-input').value = chatConfig.max_tokens;
                    }
                    if (chatConfig.temperature != null) {
                        document.getElementById('chat-temperature-input').value = chatConfig.temperature;
                        document.getElementById('chat-temp-value').textContent = chatConfig.temperature;
                    }
                    if (chatConfig.thinking_level) {
                        document.getElementById('chat-thinking-level').value = chatConfig.thinking_level;
                    }
                    if (chatConfig.agent_mode) {
                        document.getElementById('chat-agent-mode').value = chatConfig.agent_mode;
                    }
                    if (chatConfig.system_prompt) {
                        document.getElementById('chat-system-prompt-input').value = chatConfig.system_prompt;
                    }
                }
            } catch (e) {
                console.error('加载对话配置失败:', e);
            }
        }
        
        // 开关切换
        if (perConfigCheckbox) {
            perConfigCheckbox.addEventListener('change', () => {
                perConfigSection.style.display = perConfigCheckbox.checked ? 'block' : 'none';
            });
        }
        
        // 温度滑块实时更新
        const tempInput = document.getElementById('chat-temperature-input');
        const tempValue = document.getElementById('chat-temp-value');
        if (tempInput && tempValue) {
            tempInput.addEventListener('input', () => {
                tempValue.textContent = tempInput.value;
            });
        }
        
        // 保存按钮
        const saveBtn = document.getElementById('chat-save-btn');
        if (saveBtn && chatId) {
            saveBtn.addEventListener('click', async () => {
                // 保存全局部分（静默，不逐条触发保存）
                this.configManager.set('memory_rounds', parseInt(document.getElementById('chat-memory-rounds-input').value) || 50, true);
                this.configManager.set('tools_enabled', document.getElementById('chat-tools-enabled').checked, true);
                
                // 读取现有对话级配置，做 merge（避免覆盖丢失已有字段）
                let existing = {};
                try {
                    existing = await this.configManager.loadChatConfig(chatId) || {};
                } catch (e) {}
                
                const systemPrompt = document.getElementById('chat-system-prompt-input').value.trim();
                
                if (perConfigCheckbox.checked) {
                    existing.platform = document.getElementById('chat-platform-select').value;
                    existing.model = document.getElementById('chat-model-input').value;
                    existing.max_tokens = parseInt(document.getElementById('chat-max-tokens-input').value) || 65536;
                    existing.temperature = parseFloat(document.getElementById('chat-temperature-input').value) || 0.7;
                    existing.thinking_level = document.getElementById('chat-thinking-level').value;
                    existing.agent_mode = document.getElementById('chat-agent-mode').value;
                }
                // 系统提示词始终更新（空值则删除该字段）
                if (systemPrompt) {
                    existing.system_prompt = systemPrompt;
                } else {
                    delete existing.system_prompt;
                }
                
                await this.configManager.saveChatConfig(chatId, existing);
                
                this.configManager.saveConfig();
                saveBtn.textContent = '已保存 ✓';
                setTimeout(() => saveBtn.textContent = '保存对话设置', 2000);
            });
        }
    },
    
    // ═══════════════════════════════════════════
    // 联网搜索/网页分析设置
    // ═══════════════════════════════════════════
    
    renderWebSearchSettings() {
        return `
            <div class="settings-form">
                <div class="form-group">
                    <label>最大结果数</label>
                    <input type="number" id="max-results-input" value="10">
                </div>
                <div class="form-group">
                    <label>搜索语言偏好</label>
                    <select id="search-lang-select">
                        <option value="zh">中文优先</option>
                        <option value="en">英文优先</option>
                        <option value="auto">自动检测</option>
                    </select>
                </div>
            </div>
        `;
    },
    
    // ═══════════════════════════════════════════
    // 网页分析 - 浏览器检测
    // ═══════════════════════════════════════════
    
    bindWebBrowseEvents() {
        const detectBtn = document.getElementById('browser-detect-btn');
        if (detectBtn) {
            detectBtn.addEventListener('click', () => this.detectBrowser());
        }
    },
    
    async detectBrowser() {
        const browserSelect = document.getElementById('browser-select');
        const resultDiv = document.getElementById('browser-detect-result');
        const detectBtn = document.getElementById('browser-detect-btn');
        const browser = browserSelect ? browserSelect.value : 'edge';
        
        detectBtn.disabled = true;
        detectBtn.textContent = '⏳ 检测中...';
        resultDiv.style.display = 'none';
        
        try {
            const response = await fetch(`/api/browser/detect?browser=${encodeURIComponent(browser)}`);
            if (!response.ok) throw new Error('检测失败');
            const data = await response.json();
            
            const browserNames = { edge: 'Microsoft Edge', chrome: 'Google Chrome', firefox: 'Mozilla Firefox' };
            const driverNames = { edge: 'msedgedriver.exe', chrome: 'chromedriver.exe', firefox: 'geckodriver.exe' };
            const bName = browserNames[browser] || browser;
            const dName = driverNames[browser] || 'WebDriver';
            
            let html = '';
            
            // 浏览器状态
            html += `<div style="margin-bottom:10px;">`;
            if (data.installed) {
                html += `<div style="color:#2a2;">✅ <b>${bName}</b> 已安装</div>`;
                html += `<div>版本: ${data.version}</div>`;
                if (data.path && data.path !== bName) html += `<div style="font-size:12px;opacity:0.7;">路径: ${data.path}</div>`;
            } else {
                html += `<div style="color:#e55;">❌ <b>${bName}</b> 未检测到</div>`;
                if (data.install_url) {
                    html += `<div><a href="${data.install_url}" target="_blank" style="color:rgba(100,150,255,0.9);">📥 下载 ${bName}</a></div>`;
                }
            }
            html += `</div>`;
            
            // WebDriver 状态
            html += `<div style="margin-bottom:10px; padding-top:8px; border-top:1px solid rgba(0,0,0,0.08);">`;
            html += `<div style="font-weight:600; margin-bottom:4px;">WebDriver: ${dName}</div>`;
            if (data.webdriver_installed) {
                html += `<div style="color:#2a2;">✅ WebDriver 已安装${data.webdriver_version ? ` (版本: ${data.webdriver_version})` : ''}</div>`;
            } else if (data.webdriver_version) {
                html += `<div style="color:#c80;">⚠️ 版本不匹配: 检测到 ${data.webdriver_version}，浏览器需要 ${data.version}</div>`;
                html += `<div style="font-size:12px; opacity:0.7; margin-top:4px;">请下载与浏览器版本匹配的 WebDriver 替换现有文件</div>`;
            } else {
                html += `<div style="color:#c80;">⚠️ WebDriver 未检测到</div>`;
                html += `<div style="font-size:12px; opacity:0.7; margin-top:4px;">将 ${dName} 放入项目目录或添加到系统 PATH</div>`;
            }
            html += `</div>`;
            
            // 下载链接
            if (data.webdriver_download_url || data.webdriver_official_url) {
                html += `<div style="padding-top:8px; border-top:1px solid rgba(0,0,0,0.08);">`;
                html += `<div style="font-weight:600; margin-bottom:4px;">WebDriver 下载:</div>`;
                if (data.webdriver_download_url) {
                    html += `<div><a href="${data.webdriver_download_url}" target="_blank" style="color:rgba(100,150,255,0.9); word-break:break-all;">📥 下载匹配版本 (${data.version})</a></div>`;
                }
                if (data.webdriver_official_url) {
                    html += `<div style="margin-top:4px;"><a href="${data.webdriver_official_url}" target="_blank" style="color:rgba(100,150,255,0.9);">🔗 官方下载页面</a></div>`;
                }
                html += `</div>`;
            }
            
            // 使用说明
            html += `<div style="margin-top:10px; padding:8px; background:rgba(100,150,255,0.06); border-radius:6px; font-size:12px; color:inherit; opacity:0.75;">`;
            html += `<b>使用方法:</b><br>`;
            html += `1. 下载与浏览器版本匹配的 WebDriver<br>`;
            html += `2. 解压后将 ${dName} 放入项目根目录或系统 PATH<br>`;
            html += `3. 网页分析工具将自动使用 Selenium 模式`;
            html += `</div>`;
            
            resultDiv.innerHTML = html;
            resultDiv.style.display = 'block';
        } catch (error) {
            resultDiv.innerHTML = `<div style="color:#e55;">检测出错: ${error.message}</div>`;
            resultDiv.style.display = 'block';
        } finally {
            detectBtn.disabled = false;
            detectBtn.textContent = '🔍 检测浏览器环境';
        }
    },
    
    renderWebBrowseSettings() {
        return `
            <div class="settings-form">
                <div class="form-group">
                    <label>最大内容长度</label>
                    <input type="number" id="max-length-input" value="8000">
                </div>
                <div class="form-group">
                    <label>浏览超时(秒)</label>
                    <input type="number" id="browse-timeout-input" value="30">
                </div>
                <div class="form-group" style="margin-top: 16px;">
                    <label style="font-size: 14px; font-weight: 600;">🌐 浏览器环境检测</label>
                </div>
                <div class="form-group">
                    <label>选择浏览器</label>
                    <select id="browser-select">
                        <option value="edge" selected>Microsoft Edge (默认)</option>
                        <option value="chrome">Google Chrome</option>
                        <option value="firefox">Mozilla Firefox</option>
                    </select>
                </div>
                <div class="form-group">
                    <button id="browser-detect-btn" style="width:100%; padding:8px 16px; border:1px solid rgba(100,150,255,0.4); border-radius:8px; background:rgba(100,150,255,0.1); color:inherit; cursor:pointer; font-size:13px;">
                        🔍 检测浏览器环境
                    </button>
                </div>
                <div id="browser-detect-result" style="display:none; padding:12px; border-radius:8px; background:rgba(0,0,0,0.03); font-size:13px; line-height:1.8;"></div>
            </div>
        `;
    }
};
