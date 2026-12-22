-- Uninstall zotion: removes the program, the background service and the shortcut script.
on run
	display dialog "Remove zotion from this Mac?" & return & return & "This stops live mode and removes the program and the citation shortcut script. Your settings and keys stay in ~/.config/zotion (delete that folder to remove them too), and your Notion pages are not changed." buttons {"Cancel", "Remove"} default button "Cancel" with title "Uninstall zotion" with icon caution
	set res to POSIX path of (path to me) & "Contents/Resources/"
	set out to do shell script "/bin/bash " & quoted form of (res & "uninstall.sh")
	display dialog out & return & return & "If you made a shortcut in the Shortcuts app for citations, you can delete it there." buttons {"OK"} default button "OK" with title "Uninstall zotion"
end run
