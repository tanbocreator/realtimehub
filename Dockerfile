FROM python:3.11-alpine
WORKDIR /code

# 构建期代理（本机 VM 直连外网不可用，需经宿主机代理；值来自 .env 的 BUILD_PROXY）
ARG http_proxy
ARG https_proxy
ARG HTTP_PROXY
ARG HTTPS_PROXY
ARG no_proxy
ENV http_proxy=${http_proxy} \
    https_proxy=${https_proxy} \
    HTTP_PROXY=${HTTP_PROXY} \
    HTTPS_PROXY=${HTTPS_PROXY} \
    no_proxy=${no_proxy}

# 国内网络优化：Alpine 仓库使用清华镜像，避免直连官方 CDN 超时
RUN sed -i 's#dl-cdn.alpinelinux.org#mirrors.tuna.tsinghua.edu.cn#g' /etc/apk/repositories
RUN apk add --no-cache gcc musl-dev linux-headers make python3-dev openssl-dev libffi-dev git

COPY requirements.txt requirements.txt
# 国内网络优化：pip 使用清华 PyPI 镜像
RUN pip install -U setuptools pip -i https://pypi.tuna.tsinghua.edu.cn/simple
# docker overwrites the src location for editable packages so we pass in a --src path that doesnt get blatted
# https://stackoverflow.com/questions/29905909/pip-install-e-packages-dont-appear-in-docker
RUN pip install -r requirements.txt --src /usr/local/src -i https://pypi.tuna.tsinghua.edu.cn/simple

# 清空构建期代理，避免残留到运行时
ENV http_proxy= \
    https_proxy= \
    HTTP_PROXY= \
    HTTPS_PROXY=

COPY . .
# Day 7 起：应用入口为 app/main.py（chat.py 已删除）
# W7 Day2：运行镜像不带 --reload；开发热重载由 compose 的 command 覆盖
EXPOSE 9080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "9080"]
