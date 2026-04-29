# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['tg_members_to_pdf_app.py'],
    pathex=[],
    binaries=[],
    datas=[('tg_settings.py', '.'), ('tg_telegram.py', '.'), ('tg_export.py', '.')],
    hiddenimports=['telethon', 'telethon.sync', 'telethon.tl.functions.channels', 'telethon.tl.types', 'reportlab', 'reportlab.lib', 'reportlab.platypus', 'reportlab.pdfbase.ttfonts', 'openpyxl', 'openpyxl.styles'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='TelegramToPDF',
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
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='TelegramToPDF',
)
app = BUNDLE(
    coll,
    name='TelegramToPDF.app',
    icon=None,
    bundle_identifier=None,
)
