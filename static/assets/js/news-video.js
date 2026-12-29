/**
 * News videos.
 *  - .news-video-cover           opens the video in a dialog
 *  - .news-video-cover--inline   plays the video in its place (article page)
 *  - [data-news-video-player]    is a player from the start (article page, video is not the cover)
 */
(function () {
  "use strict";

  var icons = document.currentScript.dataset.icons;
  var russian = document.documentElement.lang.indexOf("ru") === 0;
  var text = russian
    ? { close: "Закрыть", error: "Браузер не может воспроизвести это видео.", open: "Открыть файл" }
    : { close: "Close", error: "This browser cannot play the video.", open: "Open the video file" };
  var controlsText = russian
    ? {
        play: "Воспроизвести", pause: "Пауза", mute: "Выключить звук", unmute: "Включить звук",
        settings: "Настройки", speed: "Скорость", normal: "Обычная", pip: "Картинка в картинке",
        enterFullscreen: "Во весь экран", exitFullscreen: "Выйти из полноэкранного режима",
        seek: "Перемотка", volume: "Громкость",
      }
    : {};

  /** Fill `holder` with a player and return a function that removes it and stops the download. */
  function mount(holder, src, poster, autoplay) {
    var video = document.createElement("video");
    holder.classList.add("news-video-player");
    video.controls = true;
    video.playsInline = true;
    video.preload = "metadata";
    if (poster) video.poster = poster;
    video.src = poster ? src : src + "#t=0.5";
    holder.replaceChildren(video);

    var player = new window.Plyr(video, {
      iconUrl: icons,
      blankVideo: "",
      controls: ["play-large", "play", "progress", "current-time", "duration", "mute", "volume", "settings", "pip", "fullscreen"],
      settings: ["speed"],
      speed: { selected: 1, options: [0.5, 0.75, 1, 1.25, 1.5, 2] },
      fullscreen: { iosNative: true },
      i18n: controlsText,
    });
    var removed = false;

    video.addEventListener("error", function () {
      if (removed) return;
      var box = document.createElement("div");
      var message = document.createElement("p");
      var link = document.createElement("a");
      box.className = "news-video-player__error";
      box.setAttribute("role", "alert");
      message.textContent = text.error;
      link.textContent = text.open;
      link.href = src;
      link.target = "_blank";
      link.rel = "noopener";
      box.append(message, link);
      holder.replaceChildren(box);
    });
    if (autoplay) video.play().catch(function () {}); // blocked autoplay: the play button stays

    return function () {
      removed = true;
      video.pause();
      player.destroy();
      video.removeAttribute("src");
      video.load();
      holder.replaceChildren();
    };
  }

  function openDialog(src, poster, title) {
    var dialog = document.createElement("dialog");
    var bar = document.createElement("div");
    var heading = document.createElement("span");
    var close = document.createElement("button");
    var holder = document.createElement("div");

    dialog.className = "news-video-dialog";
    dialog.setAttribute("aria-label", title);
    bar.className = "news-video-dialog__bar";
    heading.className = "news-video-dialog__title";
    heading.textContent = title;
    close.type = "button";
    close.className = "news-video-dialog__close";
    close.setAttribute("aria-label", text.close);
    close.textContent = "×";
    bar.append(heading, close);
    dialog.append(bar, holder);
    document.body.append(dialog);
    dialog.showModal();

    var overflow = document.documentElement.style.overflow;
    document.documentElement.style.overflow = "hidden";
    var unmount = mount(holder, src, poster, true);

    close.addEventListener("click", function () { dialog.close(); });
    dialog.addEventListener("click", function (event) {
      if (event.target === dialog) dialog.close(); // outside the player
    });
    dialog.addEventListener("close", function () {
      unmount();
      dialog.remove();
      document.documentElement.style.overflow = overflow;
    });
  }

  // One listener for the page: sliders copy their slides, and copies must work too.
  document.addEventListener("click", function (event) {
    var cover = event.target.closest(".news-video-cover");
    if (!cover) return;
    event.preventDefault();
    var data = cover.dataset;
    if (cover.classList.contains("news-video-cover--inline")) {
      var holder = document.createElement("div");
      cover.replaceWith(holder);
      mount(holder, data.newsVideoSrc, data.newsVideoPoster, true);
    } else {
      openDialog(data.newsVideoSrc, data.newsVideoPoster, data.newsVideoTitle);
    }
  });

  document.querySelectorAll("[data-news-video-player]").forEach(function (holder) {
    mount(holder, holder.dataset.newsVideoPlayer, holder.dataset.newsVideoPoster, false);
  });
})();
