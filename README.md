# Dota Voice Control

[![Stable release](https://img.shields.io/github/v/release/slonikmvp-sudo/DotaVoiceControl)](https://github.com/slonikmvp-sudo/DotaVoiceControl/releases/latest)
[![Test and build](https://github.com/slonikmvp-sudo/DotaVoiceControl/actions/workflows/windows.yml/badge.svg?branch=main)](https://github.com/slonikmvp-sudo/DotaVoiceControl/actions/workflows/windows.yml)

**Голосовое управление Dota 2 для Windows 10/11 x64.** Выберите героя, назначьте фразы и произнесите команду. Одна фраза активирует одну игровую клавишу. Микрофон и две локальные модели Vosk работают без подписки, интернета и слова активации.

[Скачать стабильную версию / Download for Windows](https://github.com/slonikmvp-sudo/DotaVoiceControl/releases/latest) · [English](#english) · [Руководство](docs/USAGE.ru.md)

![Редактор способностей и голосовых команд Pudge](docs/images/hero-editor.png)

## Установка и первая команда

1. Понадобятся Windows 10 или 11 x64 и микрофон с разрешением для классических приложений. Скачайте **Setup-x64.exe** из раздела Assets последнего релиза или распакуйте весь **Portable-x64.zip** и откройте **DotaVoiceControl.exe**. Python и модели входят в комплект.
2. Откройте **Герои**, выберите героя и сопоставьте клавиши со своими настройками Dota 2. Например, в строке Meat Hook укажите **Q** и введите **хук, крюк, кинь крюк**. Нажмите Enter для сохранения.
3. Откройте **Тестирование** и произнесите «крюк». Результат покажет фразу, уверенность, клавишу, задержку или причину отказа. Для игры вернитесь в редактор и переключитесь в окно Dota 2.

Профили включают 126 героев, кроме Invoker. Можно настроить способности, предметы, курьера и свои действия, импортировать и экспортировать профиль. Доступны три режима распознавания. **Ctrl+Alt+F8** ставит микрофон на паузу, **Ctrl+Shift+F12** включает аварийный стоп. Цель и направление выбираете вы. Quickcast следует настройкам игры.

![Встроенная проверка голосовых команд](docs/images/testing.png)

## English

Dota Voice Control maps spoken Russian or English phrases to individual Dota 2 hotkeys on Windows 10/11 x64. It listens locally through your microphone. The offline installer includes the speech models and runtime. Hero profiles, item slots and custom actions support multiple aliases and multiword phrases.

1. Download the **Setup-x64.exe** installer or extract the complete **Portable-x64.zip** archive from the [latest stable release](https://github.com/slonikmvp-sudo/DotaVoiceControl/releases/latest). Allow desktop apps to use your microphone.
2. In **Настройки** (Settings), select your microphone and recognition language. In **Герои** (Heroes), match an ability to its in-game key. For English recognition, enter English aliases such as **hook, throw hook**, then press Enter.
3. Try the phrase in **Тестирование** (Testing). Return to the editor and focus Dota 2 to use it in game. **Ctrl+Alt+F8** pauses listening. **Ctrl+Shift+F12** stops commands.

## Совместимость / Game rules

Приложение использует Windows SendInput. Прицеливание и передвижение остаются ручными. Проект независим от Valve. Совместимость с VAC и допустимость использования по правилам Dota 2 или турниров не гарантированы.

The app sends standard Windows keyboard input. Players control movement and targeting. Valve has not endorsed the project or confirmed VAC compatibility. Check the rules of your game or tournament before use.

## Код и права / Code and rights

Собственный код проекта распространяется по MIT. Модели, библиотеки, шрифты и игровые материалы регулируются условиями их правообладателей. The MIT license covers original project code; third-party components and Valve artwork have separate terms. [LICENSE](LICENSE) · [Third-party notices](licenses/NOTICE.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)
