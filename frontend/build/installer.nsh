!macro customUnInstall
  MessageBox MB_YESNO|MB_ICONQUESTION "Deseja remover também todos os projetos salvos, cache/modelos de IA e configurações locais do WorshipVS Studio para começar 100% zerado na próxima instalação?" IDNO skipCleanData
    RMDir /r "$DOCUMENTS\WorshipVS"
    RMDir /r "$LOCALAPPDATA\WorshipVS"
    RMDir /r "$APPDATA\worshipvs-studio"
  skipCleanData:
!macroend
