-- Install zotion: a small app that asks for your keys and runs install.sh.
on run
	set res to POSIX path of (path to me) & "Contents/Resources/"
	set confPath to (POSIX path of (path to home folder)) & ".config/zotion/config.toml"
	display dialog "zotion puts your Zotero citations into Notion." & return & return & "This installs it in your home folder (no admin password needed): the zotion program, the background service that formats citations as you write, and the script for the citation shortcut." buttons {"Cancel", "Install"} default button "Install" with title "Install zotion" with icon note

	set envs to ""
	if (do shell script "test -f " & quoted form of confPath & " && echo yes || echo no") is "no" then
		set zKey to my promptFor("Your Zotero API key" & return & return & "Create one at zotero.org/settings/keys: click 'Create new private key' (read-only access is enough).", "https://www.zotero.org/settings/keys", true)
		set zId to my promptFor("Your Zotero userID" & return & return & "It's the number shown on the same page: 'Your userID for use in API calls is ...'.", "https://www.zotero.org/settings/keys", false)
		set nTok to my promptFor("Your Notion integration secret (it starts with ntn_)" & return & return & "Create an internal integration at notion.so/profile/integrations and copy its secret. Then, in Notion, open the page that holds your writing, click ... > Connections and add the integration.", "https://www.notion.so/profile/integrations", true)
		set envs to "ZOTERO_API_KEY=" & quoted form of zKey & " ZOTERO_LIBRARY_ID=" & quoted form of zId & " NOTION_TOKEN=" & quoted form of nTok & " "
	end if

	try
		do shell script envs & "/bin/bash " & quoted form of (res & "install.sh") & " " & quoted form of (res & "zotion")
	on error errMsg number errNum
		if errNum is 4 then
			set r to display dialog "zotion is installed, but this check failed:" & return & return & errMsg & return & return & "Fix the value in your settings file, save it, and open this installer again." buttons {"OK", "Open settings"} default button "Open settings" with title "Install zotion" with icon caution
			if button returned of r is "Open settings" then do shell script "open -e " & quoted form of confPath
		else
			display dialog "The installation didn't finish:" & return & return & errMsg & return & return & "Details are in ~/Library/Logs/zotion-install.log" buttons {"OK"} default button "OK" with title "Install zotion" with icon stop
		end if
		return
	end try

	set r to display dialog "zotion is installed and live mode is running: type [@citekey] or [?words] in Notion and it becomes a citation." & return & return & "For the instant-citation shortcut (one time): in the Shortcuts app, make a new shortcut with a 'Run Shell Script' action containing" & return & return & "    ~/.local/bin/zotion-cite" & return & return & "and give it a key such as Control-Option-C. Then let it paste: System Settings > Privacy & Security > Accessibility > +, press Command-Shift-G, type /usr/bin/osascript." buttons {"Done", "Open Shortcuts"} default button "Open Shortcuts" with title "Install zotion"
	if button returned of r is "Open Shortcuts" then tell application "Shortcuts" to activate
end run

on promptFor(prompt, helpURL, secret)
	repeat
		if secret then
			set r to display dialog prompt default answer "" buttons {"Cancel", "Open page", "OK"} default button "OK" with title "Install zotion" with hidden answer
		else
			set r to display dialog prompt default answer "" buttons {"Cancel", "Open page", "OK"} default button "OK" with title "Install zotion"
		end if
		if button returned of r is "Open page" then
			open location helpURL
		else if text returned of r is not "" then
			return text returned of r
		end if
	end repeat
end promptFor
