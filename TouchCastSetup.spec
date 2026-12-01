# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['installer_wizard.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('dist/TouchCast.exe', 'payload'),
        ('dist/Uninstall.exe', 'payload'),
        ('LICENSE.txt', 'payload'),
        ('EULA.txt', 'payload'),
        ('THIRD_PARTY_NOTICES.txt', 'payload'),
        ('README.md', 'payload'),
        ('app_icon.ico', 'payload'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['numpy', 'cv2', 'aiohttp', 'mss', 'matplotlib'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='TouchCastSetup',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['app_icon.ico'],
    version='version_info_setup.txt',
)
