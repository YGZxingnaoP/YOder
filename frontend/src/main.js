/**
 * YOder前端主入口
 */
import 'highlight.js/styles/atom-one-dark.css';
import './styles/confirm.css';
import { WebGLBackground } from './webgl/background.js';
import { ChatManager } from './managers/chatManager.js';
import { UIManager } from './managers/uiManager.js';
import { ConfigManager } from './managers/configManager.js';
import { wallpaperMixin } from './app/wallpaper.js';
import { filesMixin } from './app/files.js';
import { chatListMixin } from './app/chatlist.js';

class YOderApp {
    constructor() {
        this.webgl = null;
        this.chatManager = null;
        this.uiManager = null;
        this.configManager = null;
        this.buttonStates = new Map();
        this.leftSidebarVisible = true;
        this.rightSidebarVisible = true;
        this.wallpaperType = 'webgl';
        this._wpStatus = {};  // 壁纸状态缓存（从 status.json 读取）
        
        // 连点计数器（壁纸彩蛋）
        this.sendClickCount = 0;
        this.sendClickTimer = null;
        
        // 文件附件暂存
        this.pendingFiles = [];
        // 当前加载的工作文件夹（由 files mixin 维护，先初始化避免 undefined）
        this.loadedFolder = '';
        
        this.init();
    }
    
    async init() {
        console.log('YOder前端初始化...');
        
        // 1. 初始化WebGL背景
        const canvas = document.getElementById('webgl-bg');
        this.webgl = new WebGLBackground(canvas);
        
        // 2. 初始化配置管理器
        this.configManager = new ConfigManager();
        await this.configManager.loadConfig();
        
        // 3. 初始化UI管理器
        this.uiManager = new UIManager(this.configManager);
        
        // 4. 初始化管理对话
        this.chatManager = new ChatManager(this.configManager, this.uiManager);
        
        // 5. 绑定事件
        this.bindEvents();

        // 恢复旧版思维链按钮状态
        if (this.configManager.get('legacy_chain')) {
            this.buttonStates.set('legacy_chain', true);
            document.getElementById('legacy-chain-btn')?.classList.add('active');
        }
        
        // 6. 初始化侧边栏状态
        this.updateSidebarLayout();
        
        // 7. 恢复壁纸设置（异步从 status.json 加载）
        await this.restoreWallpaper();
        
        // 8. 加载对话列表并恢复上次对话
        await this.loadChatList();
        
        // 尝试恢复上次活跃的对话
        if (this.chatManager.currentChatId) {
            try {
                const response = await fetch(`/api/chats/${this.chatManager.currentChatId}/history`);
                if (response.ok) {
                    const messages = await response.json();
                    if (messages.length > 0) {
                        this.chatManager.switchChat(this.chatManager.currentChatId);
                    } else {
                        // 对话存在但为空，清空UI
                        this.chatManager.currentChatId = null;
                    }
                } else {
                    // 对话不存在（已被删除）
                    this.chatManager.currentChatId = null;
                }
            } catch (e) {
                console.error('恢复对话失败:', e);
                this.chatManager.currentChatId = null;
            }
        }
        
        console.log('YOder前端初始化完成');
    }
    
    bindEvents() {
        // 发送按钮
        const sendBtn = document.getElementById('send-btn');
        const input = document.getElementById('message-input');
        
        sendBtn.addEventListener('click', () => this.handleSendClick());
        
        // 停止按钮
        const stopBtn = document.getElementById('stop-btn');
        stopBtn.addEventListener('click', () => {
            this.chatManager.stopGeneration();
        });
        
        input.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                this.handleSendClick();
            }
        });
        
        // 新建对话
        document.getElementById('new-chat-btn').addEventListener('click', () => {
            this.chatManager.createNewChat();
        });
        
        // 侧边栏切换按钮
        document.getElementById('toggle-left-sidebar').addEventListener('click', () => {
            this.toggleLeftSidebar();
        });
        
        document.getElementById('toggle-right-sidebar').addEventListener('click', () => {
            this.toggleRightSidebar();
        });
        
        // 底部工具栏按钮（带开关状态）
        this.bindToggleButton('global-settings-btn', 'global', () => {
            this.uiManager.showSettingsModal('global');
        });
        
        this.bindToggleButton('chat-settings-btn', 'chat', () => {
            this.uiManager.showSettingsModal('chat');
        });
        
        this.bindToggleButton('web-search-btn', 'web_search', () => {
            this.uiManager.showSettingsModal('web_search');
        });
        
        this.bindToggleButton('web-browse-btn', 'web_browse', () => {
            this.uiManager.showSettingsModal('web_browse');
        });
        
        this.bindToggleButton('toolbox-btn', 'toolbox', () => {
            this.uiManager.showSettingsModal('toolbox');
        });
        
        this.bindToggleButton('legacy-chain-btn', 'legacy_chain', () => {
            this.configManager.toggleLegacyChain();
        });
        
        // 关闭弹窗
        document.querySelectorAll('.close-modal').forEach(btn => {
            btn.addEventListener('click', () => {
                document.getElementById('settings-modal').style.display = 'none';
                this.resetToolbarButtons();
            });
        });
        
        // 点击弹窗外部关闭
        document.getElementById('settings-modal').addEventListener('click', (e) => {
            if (e.target === e.currentTarget) {
                document.getElementById('settings-modal').style.display = 'none';
                this.resetToolbarButtons();
            }
        });
        
        // 关闭壁纸弹窗
        document.querySelectorAll('.close-wallpaper-modal').forEach(btn => {
            btn.addEventListener('click', () => {
                document.getElementById('wallpaper-modal').style.display = 'none';
            });
        });
        
        // 壁纸选项点击
        document.querySelectorAll('.wallpaper-option').forEach(option => {
            option.addEventListener('click', (e) => {
                const wallpaper = option.dataset.wallpaper;
                if (wallpaper === 'custom') {
                    document.getElementById('wallpaper-file-input').click();
                } else {
                    this.setWallpaper(wallpaper);
                }
            });
        });
        
        // 文件选择
        document.getElementById('wallpaper-file-input').addEventListener('change', (e) => {
            const file = e.target.files[0];
            if (file) {
                this.setCustomWallpaper(file);
            }
        });
        
        // 壁纸参数滑块
        const blurSlider = document.getElementById('wallpaper-blur-slider');
        const opacitySlider = document.getElementById('wallpaper-opacity-slider');
        if (blurSlider) {
            blurSlider.addEventListener('input', () => {
                const val = blurSlider.value;
                document.getElementById('blur-value-display').textContent = `${val}px`;
                document.documentElement.style.setProperty('--wp-blur', `${val}px`);
                this._wpStatus.blur = val;
                this._saveWallpaperStatus();
            });
        }
        if (opacitySlider) {
            opacitySlider.addEventListener('input', () => {
                const val = opacitySlider.value;
                document.getElementById('opacity-value-display').textContent = `${val}%`;
                this.applyWallpaperOpacity(val);
                this._wpStatus.opacity = val;
                this._saveWallpaperStatus();
            });
        }
        
        // 右侧标签切换
        document.querySelectorAll('.tab-btn').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const tab = e.target.dataset.tab;
                document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
                document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
                e.target.classList.add('active');
                document.getElementById(`${tab}-panel`).classList.add('active');
            });
        });
        
        // 文件加载按钮
        document.getElementById('load-folder-btn').addEventListener('click', () => {
            this.loadFolder();
        });
        
        // 刷新文件列表按钮
        document.getElementById('refresh-folder-btn').addEventListener('click', () => {
            this.refreshFolder();
        });
        
        // 清除文件列表按钮
        document.getElementById('clear-folder-btn').addEventListener('click', () => {
            this.clearFolder();
        });
        
        // 文件附件按钮
        document.getElementById('attach-file-btn').addEventListener('click', () => {
            document.getElementById('chat-file-input').click();
        });
        
        // 文件选择变化
        document.getElementById('chat-file-input').addEventListener('change', (e) => {
            this.addPendingFiles(e.target.files);
            e.target.value = ''; // 重置以便重复选择同一文件
        });
        
        // 工具输出弹窗关闭按钮
        const toolModalCloseBtn = document.getElementById('tool-modal-close-btn');
        if (toolModalCloseBtn) {
            toolModalCloseBtn.addEventListener('click', () => {
                document.getElementById('tool-output-modal').style.display = 'none';
            });
        }
        // 点击弹窗背景关闭
        const toolModalOverlay = document.getElementById('tool-output-modal');
        if (toolModalOverlay) {
            toolModalOverlay.addEventListener('click', (e) => {
                if (e.target === toolModalOverlay) {
                    toolModalOverlay.style.display = 'none';
                }
            });
        }
    }
    
    /**
     * 处理发送按钮点击（含连点5次触发壁纸彩蛋）
     */
    handleSendClick() {
        const input = document.getElementById('message-input');
        const message = input.value.trim();
        
        if (message || this.pendingFiles.length > 0) {
            // 有内容或有附件，正常发送
            this.sendClickCount = 0;
            if (this.sendClickTimer) {
                clearTimeout(this.sendClickTimer);
                this.sendClickTimer = null;
            }
            input.value = '';
            const files = [...this.pendingFiles];
            this.pendingFiles = [];
            this.renderPendingFiles();
            this.chatManager.sendMessage(message, files, this.loadedFolder || '');
            return;
        }
        
        // 输入为空，计数连点
        this.sendClickCount++;
        
        if (this.sendClickTimer) {
            clearTimeout(this.sendClickTimer);
        }
        
        // 2秒内未继续点击则重置计数
        this.sendClickTimer = setTimeout(() => {
            this.sendClickCount = 0;
        }, 2000);
        
        // 连点5次触发壁纸设置
        if (this.sendClickCount >= 5) {
            this.sendClickCount = 0;
            if (this.sendClickTimer) {
                clearTimeout(this.sendClickTimer);
                this.sendClickTimer = null;
            }
            this.showWallpaperModal();
        }
    }
    
    bindToggleButton(id, stateKey, callback) {
        const btn = document.getElementById(id);
        this.buttonStates.set(stateKey, false);
        
        btn.addEventListener('click', () => {
            const currentState = this.buttonStates.get(stateKey);
            const newState = !currentState;
            this.buttonStates.set(stateKey, newState);
            
            // 更新按钮视觉状态
            if (newState) {
                btn.classList.add('active');
            } else {
                btn.classList.remove('active');
            }
            
            // 执行回调
            callback();
        });
    }
    
    toggleLeftSidebar() {
        this.leftSidebarVisible = !this.leftSidebarVisible;
        this.updateSidebarLayout();
    }
    
    toggleRightSidebar() {
        this.rightSidebarVisible = !this.rightSidebarVisible;
        this.updateSidebarLayout();
    }
    
    updateSidebarLayout() {
        const app = document.getElementById('app');
        const leftToggle = document.getElementById('toggle-left-sidebar');
        const rightToggle = document.getElementById('toggle-right-sidebar');
        
        // 更新类名
        app.classList.toggle('left-collapsed', !this.leftSidebarVisible);
        app.classList.toggle('right-collapsed', !this.rightSidebarVisible);
        
        // 更新切换按钮图标
        if (leftToggle) {
            leftToggle.querySelector('.toggle-icon').textContent = this.leftSidebarVisible ? '◀' : '▶';
        }
        if (rightToggle) {
            rightToggle.querySelector('.toggle-icon').textContent = this.rightSidebarVisible ? '▶' : '◀';
        }
    }
    
    resetToolbarButtons() {
        document.querySelectorAll('.toolbar-btn').forEach(btn => {
            btn.classList.remove('active');
        });
        this.buttonStates.forEach((_, key) => {
            this.buttonStates.set(key, false);
        });
    }
}

// 混入功能模块方法到原型
Object.assign(YOderApp.prototype, wallpaperMixin, filesMixin, chatListMixin);

// 启动应用
window.addEventListener('DOMContentLoaded', () => {
    window.app = new YOderApp();
});
