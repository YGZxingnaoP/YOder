/**
 * YOderApp - 文件夹/文件树功能模块（mixins）
 * 通过 Object.assign 挂载到 YOderApp.prototype
 */
export const filesMixin = {
    /**
     * 加载文件夹树
     * @param {boolean} saveRecord - 是否将路径持久化到 files.json（切对话恢复时无需重复保存）
     */
    async loadFolder(saveRecord = true) {
        const pathInput = document.getElementById('file-path-input');
        const path = pathInput.value.trim();
        if (!path) return;

        const fileList = document.getElementById('file-list');
        fileList.innerHTML = '<div style="padding:10px;color:rgba(0,0,0,0.5)">加载中...</div>';

        try {
            const response = await fetch(`/api/files?path=${encodeURIComponent(path)}`);
            if (!response.ok) {
                const err = await response.json().catch(() => ({}));
                fileList.innerHTML = `<div style="padding:10px;color:#e55">${this.uiManager.escapeHtml(err.detail || '加载失败')}</div>`;
                return;
            }
            const data = await response.json();
            fileList.innerHTML = '';
            fileList.appendChild(this.renderFileTree(data.tree));

            // 成功后才切换当前工作目录，避免失败路径污染后续发送
            this.loadedFolder = path;
            if (saveRecord && this.chatManager?.currentChatId) {
                await this.saveFilesToRecord();
            }
        } catch (error) {
            fileList.innerHTML = `<div style="padding:10px;color:#e55">加载失败: ${this.uiManager.escapeHtml(error.message)}</div>`;
        }
    },
    
    /**
     * 刷新文件列表（重新加载当前路径）
     * @param {boolean} saveRecord - 是否持久化路径
     */
    async refreshFolder(saveRecord = true) {
        const path = this.loadedFolder || document.getElementById('file-path-input')?.value?.trim() || '';
        if (!path) return;
        // 确保 input 显示的是当前刷新路径
        document.getElementById('file-path-input').value = path;
        await this.loadFolder(saveRecord);
    },
    
    /**
     * 静默刷新文件树（不改变路径，不保存 files.json，供发送前自动刷新用）
     */
    async refreshFolderSilently() {
        const path = this.loadedFolder || document.getElementById('file-path-input')?.value?.trim() || '';
        if (!path) return;
        
        try {
            const response = await fetch(`/api/files?path=${encodeURIComponent(path)}`);
            if (!response.ok) return;
            const data = await response.json();
            const fileList = document.getElementById('file-list');
            if (fileList) {
                fileList.innerHTML = '';
                fileList.appendChild(this.renderFileTree(data.tree));
            }
        } catch (e) {
            // 静默失败，不影响发送流程
            console.warn('静默刷新文件树失败:', e);
        }
    },
    
    /**
     * 清除文件列表
     */
    async clearFolder() {
        const fileList = document.getElementById('file-list');
        const pathInput = document.getElementById('file-path-input');
        fileList.innerHTML = '';
        pathInput.value = '';
        this.loadedFolder = '';
        
        // 删除后端 files.json
        const chatId = this.chatManager?.currentChatId;
        if (chatId) {
            try {
                await fetch(`/api/chats/${chatId}/files`, { method: 'DELETE' });
            } catch (e) {
                console.error('清除文件列表失败:', e);
            }
        }
    },
    
    /**
     * 保存文件路径到 files.json（仅保存根目录路径，不保存完整树）
     */
    async saveFilesToRecord() {
        const chatId = this.chatManager?.currentChatId;
        const path = this.loadedFolder || '';
        if (!chatId || !path) return;
        
        try {
            await fetch(`/api/chats/${chatId}/files`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path })
            });
        } catch (e) {
            console.error('保存文件列表失败:', e);
        }
    },
    
    /**
     * 从 files.json 加载已保存的文件列表（仅读取路径，然后从 API 刷新树）
     */
    async loadSavedFiles(chatId) {
        const fileList = document.getElementById('file-list');
        const pathInput = document.getElementById('file-path-input');

        try {
            const response = await fetch(`/api/chats/${encodeURIComponent(chatId)}/files`);
            if (!response.ok) return;
            const data = await response.json();

            if (data.path) {
                this.loadedFolder = data.path;
                pathInput.value = data.path;
                // 从 API 加载新鲜的文件树（不重复持久化，路径未变）
                await this.refreshFolder(false);
            } else {
                // 关键修复：切换对话时清除上一个对话遗留的工作目录
                this.loadedFolder = '';
                pathInput.value = '';
                fileList.innerHTML = '';
            }
        } catch (e) {
            console.error('加载已保存文件列表失败:', e);
        }
    },

    /**
     * 递归渲染文件树
     */
    renderFileTree(node) {
        const container = document.createElement('div');
        if (!node) return container;

        if (node.type === 'directory') {
            const item = document.createElement('div');
            item.className = 'file-tree-item directory';
            item.innerHTML = `<span>📁</span><span>${this.uiManager.escapeHtml(node.name || '')}</span>`;

            const childrenDiv = document.createElement('div');
            childrenDiv.className = 'file-tree-children';
            childrenDiv.style.display = 'none';

            item.addEventListener('click', (e) => {
                e.stopPropagation();
                childrenDiv.style.display = childrenDiv.style.display === 'none' ? 'block' : 'none';
                item.querySelector('span').textContent = childrenDiv.style.display === 'none' ? '📁' : '📂';
            });

            container.appendChild(item);

            if (node.children) {
                for (const child of node.children) {
                    childrenDiv.appendChild(this.renderFileTree(child));
                }
            }
            container.appendChild(childrenDiv);
        } else {
            const item = document.createElement('div');
            item.className = 'file-tree-item';
            const ext = String(node.name || '').split('.').pop().toLowerCase();
            const icon = ['js','ts','py','java','cpp','c','h','cs','go','rs'].includes(ext) ? '📝'
                       : ['html','htm'].includes(ext) ? '🌐'
                       : ['css','scss','less'].includes(ext) ? '🎨'
                       : ['json','xml','yaml','yml','toml'].includes(ext) ? '⚙'
                       : ['md','txt','log'].includes(ext) ? '📝' : '📄';
            item.innerHTML = `<span>${icon}</span><span>${this.uiManager.escapeHtml(node.name || '')}</span>`;
            if (node.path) item.title = node.path;
            container.appendChild(item);
        }

        return container;
    },

    /**
     * 添加文件到待发送列表
     */
    addPendingFiles(fileList) {
        const imageExts = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'ico'];
        const binaryExts = ['pdf', 'zip', '7z', 'rar',
            'exe', 'dll', 'so', 'mp3', 'mp4', 'wav', 'avi', 'mkv', 'woff', 'woff2', 'ttf', 'xlsx', 'docx', 'pptx'];
        for (const file of fileList) {
            const ext = String(file.name || '').split('.').pop().toLowerCase();
            const isImage = imageExts.includes(ext);
            const isBinary = binaryExts.includes(ext);

            if (isImage) {
                if (file.size > 8 * 1024 * 1024) {
                    this.pendingFiles.push({
                        name: file.name,
                        content: `[图片文件过大（${Math.round(file.size / 1024)}KB），已跳过视觉输入]`,
                        size: file.size,
                        kind: 'text',
                    });
                    this.renderPendingFiles();
                    continue;
                }
                // 图片按 data URL 读入，后端会转成多模态 image_url / inlineData
                const imgReader = new FileReader();
                imgReader.onload = (e) => {
                    this.pendingFiles.push({
                        name: file.name,
                        size: file.size,
                        kind: 'image',
                        mime: file.type || `image/${ext === 'jpg' ? 'jpeg' : ext}`,
                        data_url: e.target.result,
                    });
                    this.renderPendingFiles();
                };
                imgReader.onerror = () => console.error('读取图片失败:', file.name);
                imgReader.readAsDataURL(file);
                continue;
            }

            if (isBinary || file.size > 2 * 1024 * 1024) {
                // 非图片二进制/超大文件不按文本读入，避免乱码与内存暴涨
                this.pendingFiles.push({
                    name: file.name,
                    content: `[${isBinary ? '二进制' : '超大'}文件，未读取内容，仅记录文件名（${Math.round(file.size / 1024)}KB）]`,
                    size: file.size,
                    kind: 'text',
                });
                this.renderPendingFiles();
                continue;
            }

            const reader = new FileReader();
            reader.onload = (e) => {
                this.pendingFiles.push({
                    name: file.name,
                    content: e.target.result,
                    size: file.size,
                    kind: 'text',
                });
                this.renderPendingFiles();
            };
            reader.onerror = () => console.error('读取附件失败:', file.name);
            reader.readAsText(file);
        }
    },

    /**
     * 渲染待发送文件列表
     */
    renderPendingFiles() {
        const container = document.getElementById('file-attachments');
        if (this.pendingFiles.length === 0) {
            container.style.display = 'none';
            container.innerHTML = '';
            return;
        }
        container.style.display = 'flex';
        container.innerHTML = this.pendingFiles.map((f, i) => {
            const sizeStr = f.size > 1024 ? `${(f.size/1024).toFixed(1)}KB` : `${f.size}B`;
            const icon = f.kind === 'image' ? '🖼️' : '📎';
            return `<div class="file-chip">
                <span>${icon} ${this.uiManager.escapeHtml(f.name)} (${sizeStr})</span>
                <span class="remove-file" data-index="${i}">✕</span>
            </div>`;
        }).join('');

        container.querySelectorAll('.remove-file').forEach(btn => {
            btn.addEventListener('click', () => {
                this.pendingFiles.splice(parseInt(btn.dataset.index, 10), 1);
                this.renderPendingFiles();
            });
        });
    }
};
