# run_with_backup.py
import sys
import subprocess
import asyncio
from backup_db import create_backup

async def main():
    if len(sys.argv) < 2:
        print("\n❌ Usage: python run_with_backup.py <script_to_run.py>")
        print("💡 Example: python run_with_backup.py migrate_v2.py")
        return
        
    script = sys.argv[1]
    
    print(f"\n═══════════════════════════════════════")
    print(f"  [1/2] Creating Pre-Migration Backup")
    print(f"═══════════════════════════════════════")
    
    # 1. Run backup logic
    await create_backup()
    
    print(f"\n═══════════════════════════════════════")
    print(f"  [2/2] Running Migration Script: {script}")
    print(f"═══════════════════════════════════════")
    
    try:
        # Run sub-process to execute migration
        result = subprocess.run([sys.executable, script], capture_output=True, text=True)
        print(result.stdout)
        if result.stderr:
            print(f"⚠️ Error output:\n{result.stderr}")
    except Exception as e:
        print(f"❌ Failed to execute script {script}: {e}")
        
if __name__ == "__main__":
    asyncio.run(main())

