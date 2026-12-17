# What Linx cleans

Linx replies only when the clean link is different from the original. Linx always keeps parameters that it does not know, so pagination, search terms and product variants continue to work. The full lists are in [`linx/cleaner.py`](../linx/cleaner.py).

**Removed from every link** (about 150 names, plus all names that start with `utm_`, `pk_`, `mtm_`, `piwik_`, `matomo_`, `hsa_`, `vero_` or `oly_`)

| Kind | Examples |
|---|---|
| Ad click IDs | `fbclid`, `gclid`, `gbraid`, `wbraid`, `gad_source`, `gad_campaignid`, `msclkid`, `ttclid`, `twclid`, `li_fat_id`, `yclid`, `ysclid`, `ScCid`, `epik`, `srsltid` |
| Analytics | Google `_ga`, `_gl`<br>Adobe `s_cid`, `s_kwcid`, `ef_id`, `sc_*`<br>AT Internet `at_*`, `xtor`<br>comScore `ns_*`<br>Webtrends `WT.mc_id` |
| Social shares | `igshid`, `igsh`, `ig_rid`, `fb_action_ids`, `fb_ref`, `fb_source`, `ref_src`, `ref_url`, `rdt_cid` |
| Email and marketing | Mailchimp `mc_cid`, `mc_eid`<br>HubSpot `_hsenc`, `_hsmi`, `__hstc`, `__hssc`, `__hsfp`<br>Marketo `mkt_tok`<br>Klaviyo `_kx`<br>Eloqua `elq*` |
| Affiliate networks | Impact `irclickid`, CJ `cjevent`, ShareASale `sscid`, Awin `awc`, Rakuten `ranMID`, `ranEAID`, `ranSiteID`, PartnerStack `ps_xid` |
| Article widgets | Outbrain `obOrigUrl`, `ob_click_id`<br>Taboola `tblci`, `dicbo` |
| Other | Shopify `_pos`, `_sid`, `_ss`, `_psq`<br>Yahoo `guccounter`, `guce_referrer`<br>`cmpid`, `ito`, `referrer` |

Linx does **not** remove `ref` from every link, because some sites use it for real data. For example, GitHub uses `?ref=branch`.

**Removed only on specific sites.** On other sites, these names can have a real meaning. Each rule also applies to the site's subdomains and country domains.

| Site | Removed |
|---|---|
| X / Twitter | `s`, `t`, `a`, `cxt`, `rw_tt_thread`. Post links (`/status/<id>`) lose every parameter. |
| YouTube and youtu.be | `si`, `is`, `feature`, `pp`, `ab_channel`, `kw`, `source_ve_path`, `embeds_referring_euri`, `embeds_referring_origin` |
| Spotify | `si`, `nd`, `context`, `_branch_match_id`, `_branch_referrer` |
| Instagram | `igsh`, `img_index`, `srtk` |
| TikTok | `_r`, `_d`, `_t`, `u_code`, `user_id`, `timestamp`, `share_app_id`, `share_item_id`, `share_link_id`, `sender_device`, `sender_web_id`, `web_id`, `is_from_webapp`, `social_share_type`, `sec_user_id`, `checksum`, `tt_from`, `tt_medium`, `source`, `refer` |
| Reddit | `share_id`, `share_source`, `share_recommendation`, `correlation_id`, `rdt`, `ref_source`, `ref_campaign`, `chainedPosts`, `post_fullname` |
| Facebook | `mibextid`, `__cft__`, `__tn__`, `__xts__`, `rdid`, `sfnsn`, `extid`, `ref`, `fref`, `hc_ref`, `hc_location`, `paipv`, `eav`, `acontext`, `notif_id`, `notif_t`, `comment_tracking`, `xts` |
| LinkedIn | `trk`, `trkInfo`, `trackingId`, `lipi`, `rcm`, `refId`, `eBP`, `otpToken`, `original_referer`, `licu`, `originalSubdomain`, `midToken`, `midSig` |
| Pinterest | `invite_code`, `sender`, `sfo` |
| Bing | `cvid`, `form` |
| Google search | `ei`, `ved`, `oq`, `gs_lp`, `gs_lcrp`, `sca_esv`, `sxsrf`, `sclient`, `client`, `source`, `rlz`, `cd`, `cad`, `rct`, `hs`, `num` and other parameters that only the search page uses. Also the share tracking on search panels (`kgs`, `shndl`, `shem`) and Maps places (`entry`, `g_ep`, `g_st`, `skid`). Linx keeps `q`, `tbm`, `udm`, `tbs`, `start` and `hl`. |
| Amazon | `tag`, `ref`, `ref_`, `psc`, `th`, `linkCode`, `linkId`, `creative`, `creativeASIN`, `camp`, `ascsubtag`, `keywords`, `qid`, `sr`, `crid`, `sprefix`, `dib`, `dib_tag`, `content-id`, `_encoding`, `pd_rd_*`, `pf_rd_*`, `social_share`, `starsleft`, `ie`, `rsd`, `edk`, `AssociateTag`, `maas`, `aa_campaignid`, `aa_adgroupid`, `aa_creativeid`, `btn_type`, `btn_ref`, `gaOptInStatus`, `channelId`. Product links keep only `smid` (the seller). Linx removes all other parameters from them. |
| AliExpress / Temu | `spm`, `scm`, `pvid`, `algo_pvid`, `algo_exp_id`, `aff_*`, `terminal_id`, `sk`, `btsid`, `ws_ab_test`, `pdp_npi`, `curPageLogUid`, `_t`, `_x_ads_channel`, `_x_sessn_id`, `refer_page_name`, `refer_page_id`, `srcSp`, `top_gallery_url` |
| eBay | `_trkparms`, `_trksid`, `mkcid`, `mkrid`, `mkevt`, `campid`, `customid`, `toolid`, `siteid`, `amdata`, `norover`, `ssspo`, `sssrc`, `ssuid`, `widget_ver` |
| Etsy | `click_key`, `click_sum`, `frs`, `sc_g`, `organic_search_click`, `ga_order`, `ga_search_type`, `ga_view_type`, `ga_search_query`, `ref`, `ls`, `sr_prefetch`, `pf_from`, `cns`, `sts`, `content_source`, `logging_key`, `plkey`, `pro`, `sca`. Linx removes all parameters from listing links. |
| Walmart | `athbdg`, `athcpid`, `athena`, `athpgid`, `athznid`, `from`, `sid`, `veh`, `adsRedirect` |
| Best Buy | `intl`, `loc`, `acampID` |
| Shopify | `_v` |
| Google Play | everything except `id`, `hl` and `gl` |

## Other changes

X and Instagram links have their own page: [X and Instagram embeds](embeds.md).

- **Product links:** Linx reduces these links to the product ID: Amazon `/dp/<ASIN>` (plus `smid` if present; old `/exec/obidos/ASIN/...` links too, which have the affiliate tag in the path), Best Buy `/site/<sku>.p`, Walmart `/ip/<id>`, Etsy `/listing/<id>/<name>`. On other Amazon pages, Linx removes the `/ref=...` path segment.
- **YouTube share invites:** A `youtube.com/sharing/invite/<token>?s=<video>` link identifies the person who shared it. Linx changes it to a plain `/watch?v=<video>` link and does not open the invite. If the link has no video ID, Linx does not change it.
- **Discord formatting:**
  - A spoilered link (`||link||`) gets a spoilered reply.
  - A link without an embed (`<link>`) gets a reply without an embed.
  - Linx ignores links in `code` and in code blocks.
- **Tracking after the `#`:** Linx removes tracking such as `#utm_source=...`. Linx does not change page anchors, app routes (`#/inbox`) or text highlights (`#:~:text=`).
- **Redirect wrappers:** Linx replaces each wrapper with the real destination. This also works for nested and double-encoded wrappers:
  - Google `google.com/url?q=`, AMP pages (`google.com/amp/s/...`) and the AMP cache (`*.cdn.ampproject.org/c/s/...`)
  - YouTube `/redirect` (links in video descriptions)
  - Facebook `l.facebook.com`, `lm.facebook.com`, `l.messenger.com`, `l.instagram.com`
  - Outlook Safe Links, Steam's link filter, `out.reddit.com`, Tumblr `t.umblr.com`, Medium `/r/`, LinkedIn `/redir/redirect`, XING, Slack, VK, Pocket, DeviantArt, `href.li` and Amazon `/gp/redirect.html`
- **Short links:** Linx expands short links, then cleans them. Linx reads only the redirect from the shortener. It never loads the destination page. If a short code is dead and goes to a homepage, Linx does not change the link. To disable this, set `EXPAND_SHORT_LINKS=false`.
  - Site shorteners: `amzn.to`, `a.co`, `amzn.eu`, `amzn.asia`, `link.amazon`, `amzlinks.in`, `vm.tiktok.com`, `vt.tiktok.com`, `tiktok.com/t/...`, Reddit `/r/<sub>/s/...`, `spotify.link`, `spoti.fi`, `pin.it`, `apple.co`, `fb.me`, Google Maps `maps.app.goo.gl`, Google `g.co`
  - General shorteners: `bit.ly`, `j.mp`, `t.co`, `tinyurl.com`, `ow.ly`, `buff.ly`, `rb.gy`, `cutt.ly`, `is.gd`, `v.gd`, `rebrand.ly`, `tiny.cc`, `shorturl.at`, `s.id`, `dlvr.it`, `trib.al`, `bl.ink`, `smarturl.it`, `goo.gl`, and `share.google` and `search.app` (links shared from the Google app). For these, Linx always replies to show the real destination.

## Customizing

The lists of tracking parameters are at the top of [`linx/cleaner.py`](../linx/cleaner.py):

- `GLOBAL_TRACKING_PARAMS` and `GLOBAL_TRACKING_PREFIXES` apply to all links.
- `SITE_RULES` apply only to specific sites. For example, `si` is tracking on YouTube and Spotify, but it may have a real meaning on other sites.
- `UNWRAPPERS` lists the redirect wrappers.

[`linx/shortlinks.py`](../linx/shortlinks.py) lists the supported short-link services. Linx contacts only those hosts.
