# -*- mode: python ; coding: utf-8 -*-
import sys
import os

from PyInstaller.utils.hooks import collect_all

block_cipher = None

# Директория проекта
project_dir = os.path.abspath(os.getcwd())

datas = [
    (os.path.join(project_dir, 'static'), 'static'),
    # Корневой сертификат НУЦ Минцифры для запросов к GigaChat
    (os.path.join(project_dir, 'assets', 'certs'), os.path.join('assets', 'certs')),
]
binaries = []

# Добавляем .env или .env.example если существуют
if os.path.exists(os.path.join(project_dir, '.env.example')):
    datas.append((os.path.join(project_dir, '.env.example'), '.'))

hidden_imports = [
    'src',
    'src.core',
    'src.core.paths',
    'src.core.config',
    'src.core.contacts',
    'src.core.errors',
    'src.db',
    'src.db.connection',
    'src.db.defaults',
    'src.db.schema',
    'src.db.vacancies',
    'src.db.resumes',
    'src.db.settings',
    'src.db.providers',
    'src.db.telegram',
    'src.db.database',
    'src.clients',
    'src.clients.base',
    'src.clients.factory',
    'src.clients.browser',
    'src.clients.habr',
    'src.clients.hirify',
    'src.clients.telegram',
    'src.clients.llm',
    'src.clients.llm.schemas',
    'src.clients.llm.catalog',
    'src.clients.llm.parsers',
    'src.clients.llm.prompts',
    'src.clients.llm.analyzer',
    'src.pipeline',
    'src.pipeline.runner',
    'src.pipeline.processing',
    'src.pipeline.resume_tailor',
    'src.pipeline.resume_pdf',
    'src.api',
    'src.api.app',
    'src.api.security',
    'src.api.state',
    'src.api.routes',
    'src.api.routes.auth',
    'src.api.routes.platform',
    'src.api.routes.settings',
    'src.api.routes.vacancies',
    'src.api.routes.pipeline',
    'src.api.routes.telegram',
    'src.desktop',
    'src.desktop.launcher',
    'uvicorn',
    'uvicorn.logging',
    'uvicorn.loops',
    'uvicorn.loops.auto',
    'uvicorn.protocols',
    'uvicorn.protocols.http',
    'uvicorn.protocols.http.auto',
    'uvicorn.protocols.http.h11_impl',
    'uvicorn.protocols.websockets',
    'uvicorn.protocols.websockets.auto',
    'fastapi',
    'starlette',
    'starlette.middleware',
    'starlette.middleware.cors',
    'pydantic',
    'pydantic_core',
    'google',
    'google.genai',
    'requests',
    'dotenv',
    'sqlite3',
    'playwright',
    'playwright.sync_api',
    'webview',
    'webview.platforms.cocoa',
    'webview.platforms.edgechromium',
    'webview.platforms.winforms',
    'clr_loader',
    'pythonnet',
    'clr',
    'objc',
    'AppKit',
    'Foundation',
    'WebKit',
]

# Автоматически собираем бинарники и ресурсы для webview, pythonnet, clr_loader
for pkg in ['clr_loader', 'pythonnet', 'webview']:
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
        datas += pkg_datas
        binaries += pkg_binaries
        hidden_imports += pkg_hidden
    except Exception:
        pass

a = Analysis(
    ['desktop.py'],
    pathex=[project_dir],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'scipy', 'numpy'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='HH_AI_Applier',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(project_dir, 'assets', 'icon.ico') if os.path.exists(os.path.join(project_dir, 'assets', 'icon.ico')) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='HH_AI_Applier',
)

if sys.platform == 'darwin':
    app = BUNDLE(
        coll,
        name='HH_AI_Applier.app',
        icon=os.path.join(project_dir, 'assets', 'icon.icns') if os.path.exists(os.path.join(project_dir, 'assets', 'icon.icns')) else None,
        bundle_identifier='com.hh.jobapplier',
        info_plist={
            'CFBundleName': 'Offerly',
            'CFBundleDisplayName': 'Offerly',
            'CFBundleVersion': '2.7.1',
            'CFBundleShortVersionString': '2.7.1',
            'NSHighResolutionCapable': 'True',
            'NSRequiresAquaSystemAppearance': 'False',
        }
    )
