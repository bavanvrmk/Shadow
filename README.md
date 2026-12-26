# Shadow

**A Windows assistant you can talk to, type to, and interrupt.**

Shadow can act as your shadow while you work. Ask it to arrange your windows, check a schedule, or draft something in another app. If your plans change, tell it what to do instead.

We started Shadow for Hacktoberfest. **Shadow is under production** and still in active development.

## What can it do?

Imagine getting ready for class. Start with “Shadow, what classes do I have today?” If you’ve linked your timetable in Settings, Shadow can read it and speak the answer. Then ask “Did anyone cancel class?” to check recent WhatsApp chats. It may miss updates outside the conversations it reviews.

| Try saying | What Shadow can do |
| --- | --- |
| “Open WhatsApp and Spotify side by side.” | Launch both apps and check their window positions. |
| “Write a short essay about solar power in Notepad.” | Generate the text and type it into the editor. |
| “What about tomorrow?” | Use the previous question and its source to answer a follow-up. |
| “Repeat that slower.” | Replay a spoken answer at a lower speed. |
| “Never mind.” | Cancel a question Shadow is waiting for you to answer. |

Press **Ctrl+Space** to type or **Ctrl+Shift+Space** to listen. Say “Shadow” to start a voice command. While an answer is visible, you can ask a follow-up without repeating the name.

## Get the current build

The voice and desktop features above are in [the development branch](https://github.com/bavanvrmk/Shadow/tree/phase/shadow). The `main` branch holds the earlier Windows prototype, which uses Qwen vision models with llama.cpp. Follow [the current setup guide](https://github.com/bavanvrmk/Shadow/blob/phase/shadow/README.md#setup-and-usage) to run Shadow with Google Antigravity.

Review the changes in [pull request #1](https://github.com/bavanvrmk/Shadow/pull/1). The current build can send prompts and task evidence to Google. Use it only with information you are comfortable sharing.

## License

Shadow is available under the [MIT License](LICENSE). Third-party libraries, models, and services retain their own licenses and terms.
