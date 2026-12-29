install_deps_server:
	-sudo apt update
	-sudo apt install htop vim tmux neovim tig
	-[ ! -d ~/.fzf ] && git clone --depth 1 https://github.com/junegunn/fzf.git ~/.fzf
	-[ -d ~/.fzf ] && ~/.fzf/install
	-curl -L git.io/antigen > ~/dotfiles/zsh/antigen.zsh
	-[ ! -d ~/.asdf ] && git clone https://github.com/asdf-vm/asdf.git ~/.asdf

install_deps:
	-sudo apt update
	-sudo apt install -y xinit sudo vim net-tools git gnupg make curl zsh tmux tig \
		rxvt-unicode-256color network-manager xfce4-clipman htop gcc autoconf g++ libpq-dev python3-venv \
		pm-utils
	-[ ! -d ~/.fzf ] && git clone --depth 1 https://github.com/junegunn/fzf.git ~/.fzf
	-[ -d ~/.fzf ] && ~/.fzf/install
	-curl -L git.io/antigen > ~/dotfiles/zsh/antigen.zsh
	-[ ! -d ~/.asdf ] && git clone https://github.com/asdf-vm/asdf.git ~/.asdf

		#binutils bison gcc build-essential rxvt-unicode-256color \
		#ttf-mscorefonts-installer fonts-inconsolata \
		#imagemagick libimage-exiftool-perl libreadline6-dev libssl-dev \
		#libxml2-dev libxslt-dev nginx openssl libmysql++-dev mongodb-server \
		#redis-server

symlinks_server:
	-mkdir -p ~/.config
	-@$(call link,~/dotfiles/bashrc,~/.bashrc)
	-@$(call link,~/dotfiles/zsh,~/.zsh)
	-@$(call link,~/.zsh/zshrc,~/.zshrc)
	-@$(call link,~/dotfiles/zsh/zprofile,~/.zprofile)
	#-ln -snf ~/dotfiles/vim ~/.vim
	-@$(call link,~/dotfiles/nvim,~/.config/nvim)
	-mkdir -p ~/.vim
	-@$(call link,~/dotfiles/nvim/autoload,~/.vim/autoload)
	-@$(call link,~/dotfiles/vim/vimrc,~/.vimrc)
	-@$(call link,~/dotfiles/tmux,~/.tmux)
	-@$(call link,~/dotfiles/tmux/tmux.conf,~/.tmux.conf)
	-@$(call link,~/dotfiles/gitconfig,~/.gitconfig)

# $(call link,source,destination): replaces a symlink, never a real file or folder.
link = if [ -e $(2) ] && [ ! -L $(2) ]; then \
	echo "kept $(2): a real file, not replaced by a link to $(1)"; \
	else ln -snf $(1) $(2); fi

symlinks:
	-mkdir -p ~/.config
	-@$(call link,~/dotfiles/profile,~/.profile)
	-@$(call link,~/dotfiles/Xsession,~/.Xsession)
	-@$(call link,~/dotfiles/zsh,~/.zsh)
	-@$(call link,~/.zsh/zshrc,~/.zshrc)
	-@$(call link,~/dotfiles/zsh/zprofile,~/.zprofile)
	-@$(call link,~/dotfiles/bashrc,~/.bashrc)
	-@$(call link,~/dotfiles/tmux,~/.tmux)
	-@$(call link,~/dotfiles/tmux/tmux.conf,~/.tmux.conf)
	#-ln -snf ~/dotfiles/vim ~/.vim
	#-ln -snf ~/.vim/vimrc ~/.vimrc
	-@$(call link,~/dotfiles/nvim,~/.config/nvim)
	-mkdir -p ~/.vim
	#-ln -snf ~/dotfiles/nvim/autoload ~/.vim/autoload
	-@$(call link,~/dotfiles/vim/vimrc,~/.vimrc)
	-@$(call link,~/dotfiles/gitconfig,~/.gitconfig)
	-mkdir -p ~/.local/bin
	-@$(call link,~/dotfiles/herdr/plugins/review-queue/review-queue,~/.local/bin/review-queue)
	-@$(call link,~/dotfiles/bin/gnome-control-center,~/.local/bin/gnome-control-center)
	-mkdir -p ~/.config/herdr
	-@$(call link,~/dotfiles/herdr/config.toml,~/.config/herdr/config.toml)
	-mkdir -p ~/.config/cockpit
	-@$(call link,~/dotfiles/cockpit/config.json,~/.config/cockpit/config.json)
	@if [ ! -d ~/.claude/skills/.git ] || [ ! -d ~/.claude/skills/cockpit-routines ]; then \
		echo "cockpit routines not linked: clone claude-skills into ~/.claude/skills first (see README)"; \
	else \
		$(call link,~/.claude/skills/cockpit-routines,~/.config/cockpit/routines); \
	fi
	-mkdir -p ~/.config/glab-cli
	-@$(call link,~/dotfiles/glab/config.yml,~/.config/glab-cli/config.yml)
	@if command -v herdr >/dev/null 2>&1; then \
		herdr integration install claude; \
		herdr integration install opencode; \
		herdr plugin link ~/dotfiles/herdr/plugins/review-queue; \
		herdr plugin link ~/dotfiles/herdr/plugins/release-queue; \
		herdr plugin link ~/dotfiles/herdr/plugins/tab-titles; \
		herdr plugin link ~/dotfiles/herdr/plugins/pinned-spaces; \
		herdr plugin link ~/dotfiles/herdr/plugins/agent-meta; \
	else \
		echo "herdr not installed, skipping integrations"; \
	fi
	-@$(call link,~/dotfiles/i3,~/.config/i3)
	-@$(call link,~/dotfiles/i3status,~/.config/i3status)
	-@$(call link,~/dotfiles/ghostty,~/.config/ghostty)
	-@$(call link,~/dotfiles/Xdefaults,~/.Xdefaults)
	-@$(call link,~/dotfiles/setxkbmaprc,~/.setxkbmaprc)
	-@$(call link,~/dotfiles/gemrc,~/.gemrc)
	#-ln -snf ~/dotfiles/base16-shell ~/.base16-shell
	#-ln -snf ~/dotfiles/irbrc ~/.irbrc
	#-ln -snf ~/dotfiles/awesome ~/.config/awesome
	-mkdir -p ~/.claude
	-@$(call link,~/dotfiles/claude/CLAUDE.md,~/.claude/CLAUDE.md)
	-base16_porple

init_subtrees:
	-git subtree add --prefix=base16-xresources https://github.com/base16-templates/base16-xresources master --squash
	-git subtree add --prefix=base16-shell https://github.com/chriskempson/base16-shell master --squash
	-git subtree add --prefix=fonts https://github.com/powerline/fonts master --squash
	-[ -d ~/dotfiles/fonts ] && ~/dotfiles/fonts/install.sh

update_subtrees:
	-git subtree pull --prefix=base16-xresources --squash https://github.com/base16-templates/base16-xresources master
	-git subtree pull --prefix=base16-shell --squash https://github.com/chriskempson/base16-shell master
	-git subtree pull --prefix=fonts --squash https://github.com/powerline/fonts master
	-[ -d ~/dotfiles/fonts ] && ~/dotfiles/fonts/install.sh

install_iptvnator:
	-~/dotfiles/bin/install_iptvnator

# --- GitLab CLI ---------------------------------------------------------------
# Token goes in the keyring (glab's default when one is available; never pass
# --insecure-storage), never in glab/config.yml, which is versioned.

GLAB_VERSION := 1.135.0
GLAB_TARBALL := glab_$(GLAB_VERSION)_linux_amd64.tar.gz
GLAB_URL := https://gitlab.com/api/v4/projects/gitlab-org%2Fcli/packages/generic/glab/$(GLAB_VERSION)

install_glab:
	rm -rf /tmp/glab-install && mkdir -p /tmp/glab-install
	curl -sSfL -o /tmp/glab-install/$(GLAB_TARBALL) "$(GLAB_URL)/$(GLAB_TARBALL)"
	curl -sSfL -o /tmp/glab-install/checksums.txt "$(GLAB_URL)/checksums.txt"
	cd /tmp/glab-install && grep " $(GLAB_TARBALL)$$" checksums.txt | sha256sum -c -
	tar -xzf /tmp/glab-install/$(GLAB_TARBALL) -C /tmp/glab-install bin/glab
	mkdir -p ~/bin && install -m 755 /tmp/glab-install/bin/glab ~/bin/glab
	rm -rf /tmp/glab-install
	~/bin/glab version

# glab rewrites these two dates in its config on its own: the clean filter pins
# them in what git sees, so only real config changes show up in the diff.
# The filter is local config, not versioned (.gitattributes only names it):
# re-run this on every machine and after every fresh clone.
glab_filter:
	git -C ~/dotfiles config filter.glab-config.clean "sed -E 's/^( *(last_update_check_timestamp|oauth2_expiry_date): ).*/\\1\"1970-01-01T00:00:00Z\"/'"
	@printf 'filter enabled: %s\n' "$$(git -C ~/dotfiles config filter.glab-config.clean)"

# --- Credential leak protection --------------------------------------------

GITLEAKS_VERSION := 8.30.1

install_gitleaks:
	curl -sSfL -o /tmp/gitleaks.tar.gz "https://github.com/gitleaks/gitleaks/releases/download/v$(GITLEAKS_VERSION)/gitleaks_$(GITLEAKS_VERSION)_linux_x64.tar.gz"
	tar -xzf /tmp/gitleaks.tar.gz -C /tmp gitleaks
	mkdir -p ~/bin && install -m 755 /tmp/gitleaks ~/bin/gitleaks
	~/bin/gitleaks version

# core.hooksPath is local config, not versioned: re-run this on every machine
# and after every fresh clone.
install_hooks:
	git -C ~/dotfiles config core.hooksPath githooks
	@echo "hooks enabled: $$(git -C ~/dotfiles config core.hooksPath)"

secrets_setup: install_gitleaks install_hooks

# Scan the working tree (including untracked files).
scan:
	gitleaks dir --no-banner -v .

# Scan the whole history.
scan_history:
	gitleaks git --no-banner -v .

.PHONY: install_gitleaks install_hooks secrets_setup scan scan_history install_glab glab_filter
