#!/bin/zsh
# Schedules jobs.ebay_daily on this Mac every day at 3:00 via launchd.
# If the Mac is asleep at 3:00 the job runs when it wakes; caffeinate keeps it awake while running.
#
#   deploy/install_ebay_daily.sh            install or update
#   deploy/install_ebay_daily.sh remove     uninstall
# Logs: data/logs/ebay-daily.log

set -e
REPO=$(cd "$(dirname "$0")/.." && pwd)
LABEL=com.wiitriviavault.ebay-daily
PLIST=~/Library/LaunchAgents/$LABEL.plist

launchctl bootout gui/$UID/$LABEL 2>/dev/null || true
if [[ "$1" == "remove" ]]; then
  rm -f "$PLIST"
  echo "Removed $LABEL"
  exit 0
fi

mkdir -p "$REPO/data/logs" ~/Library/LaunchAgents
cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string><string>-i</string>
    <string>$REPO/.venv/bin/python</string><string>-W</string><string>ignore</string>
    <string>-m</string><string>jobs.ebay_daily</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>3</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>$REPO/data/logs/ebay-daily.log</string>
  <key>StandardErrorPath</key><string>$REPO/data/logs/ebay-daily.log</string>
</dict>
</plist>
PLIST
launchctl bootstrap gui/$UID "$PLIST"
echo "Installed $LABEL: runs daily at 3:00. Start now with: launchctl kickstart gui/$UID/$LABEL"
