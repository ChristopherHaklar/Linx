# X and Instagram embeds

Discord often shows no embed, or a poor one, for X and Instagram links. Linx changes these links to embed-fixer sites. For automatic replies, Linx also makes the embed itself, with the photos and videos uploaded. When Linx cannot make its own embed, it posts the embed-fixer link.

## X / Twitter

Linx changes `x.com` and `twitter.com` post links (`/status/<id>`) to `fixvx.com`. Other X pages, such as broadcasts and profiles, stay on X. This includes `www.`, `m.` and `mobile.` links. To disable this, set `FIX_X_LINKS=false`.

- **Linx's own X embeds:** For automatic replies, Linx reads the post from the [FxEmbed API](https://docs.fxembed.com/api/introduction) (`api.fxtwitter.com`) and makes the embed itself: author, text, stats and up to 4 photos. Linx uploads videos as MP4 files, so Discord always plays them, and turns GIFs back into looping `.gif` files inside the embed (this needs `ffmpeg`, which the Docker image includes; without it GIFs are uploaded as MP4s that don't loop). (fixvx gives Discord GIFs as animated AVIF files, which often show no preview.) Linx needs the **Attach Files** permission for this.
- Linx posts the fixvx link instead when the API does not answer, when the post is marked sensitive, when a video is too large to upload to the server, when the post has media that Linx cannot show (such as broadcasts), and when the link is spoilered or posted without an embed. `/clean` and **Clean links** always post the fixvx link.
- **Context:** when the post quotes another or replies to one, Linx's reply shows that conversation the way X does, oldest post first, with the linked post's card last. Every card says which post above it it is replying to or quoting. The linked post's card has X's blue edge and the context cards are grey, so it stands out. Up to 3 replied-to posts are shown per post, up to Discord's 10 cards in all, with a "More context on X" link when there's more. When the linked post has no photos or video of its own, Linx shows the quoted post's. An uploaded video sits above all the cards, because Discord puts uploads before embeds. When one message has several X links, there's no room for this, so each card shows the post it quotes inside it instead.
- **Replies:** like on X, the card says who the post replies to and drops the @mentions at the start of the text.
- **Translation:** posts in another language show the API's English translation, with "Translated from …" in the footer. To translate into another language, set `X_TRANSLATE_TO` to its code (such as `de`); to turn translation off, set it to nothing (`X_TRANSLATE_TO=`).
- To disable this and always post fixvx links, set `X_API_EMBEDS=false`.

## Instagram

Discord shows no embed for Instagram links. So Linx changes Instagram post and reel links to `kkinstagram.com`, which gives Discord the video or image. Story and profile links stay on Instagram. To disable this, set `FIX_INSTAGRAM_LINKS=false`. To use a different embed-fixer site, set `INSTAGRAM_FIX_HOST`. These sites often stop working, so check this first when Instagram embeds fail.

- **Linx's own Instagram embeds:** For automatic replies, Linx reads public posts and reels with [yt-dlp](https://github.com/yt-dlp/yt-dlp), which needs no Instagram login, and makes the card itself: author, caption, likes, comments and date, in Instagram pink. Reels and videos are uploaded as MP4 files. Photos are uploaded too, all of them up to Discord's limit of 10, in galleries of 4, because Instagram's image links expire within days. What doesn't fit gets a "+N more on Instagram" link. Linx needs the **Attach Files** permission for this.
- Linx posts the embed-fixer link instead when yt-dlp can't read the post (private or deleted posts, or Instagram blocking it for asking too often), when the media is too large to upload, and when the link is spoilered or posted without an embed. Instagram changes often, so yt-dlp needs updates: each Docker rebuild installs its latest version. To disable this and always post the fixer link, set `INSTAGRAM_EMBEDS=false`.
