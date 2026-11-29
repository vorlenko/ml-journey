# Короткие команды для образа web-scraper.
#   make build                    собрать образ
#   make test                     прогнать тесты скрейпера внутри Docker
#   make run                      скачать заголовки с Hacker News в ./output/titles.csv
#   make run URL=https://habr.com/ru/articles/ ARGS="-n 5 -o habr.csv"
#   make clean                    удалить образ и ./output

IMAGE   ?= web-scraper
CONTEXT := ../web-scraper
URL     ?= https://news.ycombinator.com/
ARGS    ?=

.PHONY: build test run shell clean

build:
	docker build -f Dockerfile -t $(IMAGE) $(CONTEXT)

test:
	docker build -f Dockerfile --target test -t $(IMAGE):test $(CONTEXT)

# --user: файлы в ./output принадлежат вам, а не пользователю из контейнера (важно на Linux)
run: build
	mkdir -p output
	docker run --rm --user "$$(id -u):$$(id -g)" -v "$(CURDIR)/output:/data" $(IMAGE) $(URL) $(ARGS)

shell: build
	docker run --rm -it --entrypoint bash $(IMAGE)

clean:
	-docker image rm $(IMAGE) $(IMAGE):test
	rm -rf output
