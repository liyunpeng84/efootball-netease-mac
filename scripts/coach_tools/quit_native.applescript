on run argv
    set wantedPID to (item 1 of argv) as integer
    set wantedName to item 2 of argv
    tell application "System Events"
        set p to first application process whose unix id is wantedPID
        if (name of p as text) is not wantedName then error "Target process changed"
        set frontmost of p to true
        delay 0.4
        tell p
            set appMenu to menu 1 of menu bar item wantedName of menu bar 1
            set itemName to "Quit " & wantedName
            if not (exists menu item itemName of appMenu) then set itemName to "退出 " & wantedName
            if not (exists menu item itemName of appMenu) then error "Normal Quit not found"
            set quitItem to menu item itemName of appMenu
            if not (enabled of quitItem) then error "Normal Quit disabled"
            click quitItem
        end tell
    end tell
end run
