# EC2 배포 구조

`compose.local.yml`은 개발자 로컬 인프라용이고, EC2 배포에는 `compose.deploy.yml`을 사용한다.

## dev Tailscale 연동 전제

dev의 원격 실시간 HLS와 Raspberry Pi 5 녹화 업로드는 EC2와 미디어 장비 사이의 Tailscale 연결에 의존하는 목표 구성이다. 장비 태그, 최소 권한 Grants, 설치·검증·복구 절차는 [dev Tailscale 연동 운영](<../docs/Tailscale 연동 운영.md>)을 따른다. master에는 적용하지 않는다.

Tailscale 적용 시 dev MinIO만 EC2 loopback 포트에 publish하고 Tailscale Serve TCP forwarder로 tailnet `9000`에 연결한다. 공인 인터페이스나 EC2 보안 그룹에 MinIO 포트를 공개하지 않는다. 이 Compose·Nginx 변경과 실제 장비 등록은 별도 구현 작업이다.

## 전체 구조

```mermaid
flowchart TB
    Reporter["신고자<br/>일반 사용자"]
    OfficeAdmin["관리실 관리자"]
    Developer["일반 개발자<br/>로컬 개발·dev 확인"]
    InfraOperator["인프라 담당자<br/>Jenkins·EC2 관리"]
    Embedded["임베디드 장치<br/>Jetson·카메라"]

    GitLab["GitLab<br/>dev / master"]
    Jenkins["Jenkins<br/>빌드·테스트·배포"]
    HTTP["HTTP :80<br/>HTTPS redirect"]
    HTTPS["HTTPS :443"]

    subgraph EC2["EC2 1대"]
        Docker["Docker Engine"]
        Nginx["Nginx 컨테이너<br/>외부 :80 / :443"]

        subgraph DEV["dev Docker 네트워크"]
            DevReporter["신고자 프론트 dev<br/>내부 :80"]
            DevAdmin["관리자 프론트 dev<br/>내부 :80"]
            DevBackend["백엔드 dev<br/>내부 :8080"]
            DevInfra["MySQL · RabbitMQ · MinIO"]
        end

        subgraph PROD["master Docker 네트워크"]
            ProdReporter["신고자 프론트 master<br/>내부 :80"]
            ProdAdmin["관리자 프론트 master<br/>내부 :80"]
            ProdBackend["백엔드 master<br/>내부 :8080"]
            ProdInfra["MySQL · RabbitMQ · MinIO"]
        end
    end

    Reporter -->|"운영 도메인 :443"| HTTPS
    OfficeAdmin -->|"관리자 도메인 :443"| HTTPS
    Developer -->|"dev 도메인 :443"| HTTPS
    HTTP -->|"301 redirect"| HTTPS
    HTTPS --> Nginx

    Nginx -->|"운영 신고자 도메인"| ProdReporter
    Nginx -->|"운영 관리자 도메인"| ProdAdmin
    Nginx -->|"운영 /api"| ProdBackend
    Nginx -->|"dev 신고자 도메인"| DevReporter
    Nginx -->|"dev 관리자 도메인"| DevAdmin
    Nginx -->|"dev /api"| DevBackend

    DevReporter --> DevBackend
    DevAdmin --> DevBackend
    ProdReporter --> ProdBackend
    ProdAdmin --> ProdBackend
    DevBackend --> DevInfra
    ProdBackend --> ProdInfra
    Embedded -->|"환경별 API"| DevBackend
    Embedded -->|"운영 API"| ProdBackend

    Developer -->|"코드 push / MR"| GitLab
    GitLab --> Jenkins
    Jenkins -->|"dev 배포"| DEV
    Jenkins -->|"master 배포"| PROD
    InfraOperator -->|"서버·Docker·Nginx 관리"| EC2
    InfraOperator -->|"Jenkins 관리"| Jenkins
```

외부에 공개되는 포트는 Nginx의 `80`, `443`뿐이다. 백엔드와 DB·RabbitMQ·MinIO는 Docker 내부 네트워크에서 통신한다. dev Tailscale 적용 시 MinIO의 예외 publish도 EC2 loopback으로만 제한한다.

## 컨테이너 구성

- 외부 공개: `eyesonu-nginx`의 `80`, `443`만 공개
- dev: 관리자 프론트, 신고자 프론트, 백엔드, MySQL, RabbitMQ, MinIO
- master: 관리자 프론트, 신고자 프론트, 백엔드, MySQL, RabbitMQ, MinIO
- 백엔드와 인프라 컨테이너에는 공인 인터페이스를 향한 `ports`를 사용하지 않는다. dev Tailscale 적용 시 dev MinIO만 loopback 전용 `ports`를 사용한다.
- dev/master는 Docker 네트워크와 데이터 볼륨을 분리한다.

## EC2 최초 준비

1. Docker Engine과 Docker Compose plugin을 설치한다.
2. 저장소를 Jenkins workspace 또는 EC2 배포 디렉터리에 checkout한다.
3. `infra/.env.deploy.example`을 `infra/.env.deploy`로 복사하고 모든 `change-me` 값을 교체한다.
4. `infra/nginx/conf.d/default.conf`의 도메인과 인증서 경로를 실제 도메인에 맞춘다.
5. 인증서와 ACME 디렉터리를 준비한다.

```bash
mkdir -p infra/certbot/www infra/certbot/conf
```

인증서를 발급한 뒤 다음 경로가 존재해야 한다.

```text
infra/certbot/conf/live/example.com/fullchain.pem
infra/certbot/conf/live/example.com/privkey.pem
```

`example.com`은 실제 인증서 디렉터리명으로 바꾼다.

### 최초 HTTPS 인증서 발급

최초에는 인증서가 없으므로 HTTPS 설정이 포함된 Nginx를 먼저 실행하면 안 된다. Nginx가 `443` 설정을 읽다가 인증서 파일이 없어 종료되기 때문이다. 다음 순서로 부트스트랩한다.

1. 모든 도메인의 DNS A 레코드를 EC2 공인 IP로 연결한다.
2. AWS 보안 그룹에서 `80`을 임시 또는 상시로 허용한다.
3. Nginx 컨테이너가 실행 중이면 중지해 `80`을 비운다.
4. 저장소 루트에서 Certbot standalone 발급 스크립트를 실행한다.

```bash
sh infra/scripts/bootstrap-certificates.sh \
  example.com \
  admin@example.com \
  admin.example.com \
  dev.example.com \
  admin-dev.example.com
```

첫 번째 도메인이 인증서 디렉터리 이름이 된다. 따라서 Nginx 설정의 다음 경로와 일치해야 한다.

```text
infra/certbot/conf/live/example.com/fullchain.pem
infra/certbot/conf/live/example.com/privkey.pem
```

인증서 발급이 성공한 뒤에만 Compose로 Nginx와 애플리케이션을 실행한다.

```bash
docker compose --env-file infra/.env.deploy \
  -f infra/compose.deploy.yml --profile dev up -d --build
docker compose --env-file infra/.env.deploy \
  -f infra/compose.deploy.yml --profile master up -d --build
```

인증서 갱신은 Nginx가 제공하는 ACME webroot를 사용한다.

```bash
docker run --rm \
  -v "$PWD/infra/certbot/conf:/etc/letsencrypt" \
  -v "$PWD/infra/certbot/www:/var/www/certbot" \
  certbot/certbot:latest renew --webroot -w /var/www/certbot

docker compose \
  --env-file infra/.env.deploy \
  -f infra/compose.deploy.yml \
  exec nginx nginx -s reload
```

## 수동 배포 확인

Jenkins agent가 Docker Engine이 설치된 EC2에서 실행되는 경우:

```bash
sh infra/scripts/cleanup-legacy-containers.sh
docker compose --env-file infra/.env.deploy \
  -f infra/compose.deploy.yml --profile dev up -d --build

docker compose --env-file infra/.env.deploy \
  -f infra/compose.deploy.yml --profile master up -d --build
```

두 명령은 서로 다른 profile만 갱신하므로 dev와 master 컨테이너가 함께 실행된다.

## Jenkins 동작

- `dev` push: 전체 빌드·테스트 후 dev profile 배포
- `master` push 또는 merge 반영: 전체 빌드·테스트 후 master profile 배포
- Merge Request: 빌드·테스트만 수행하고 배포하지 않음
- 배포는 각 컨테이너의 healthcheck가 통과할 때까지 최대 180초 대기하며, 실패하면 Jenkins도 실패 처리
- 배포 전 기존 Jenkinsfile이 사용하던 컨테이너 이름만 제거
- Docker volume과 image는 자동 삭제하지 않음

Jenkins는 배포 시 EC2 호스트의 `infra/scripts/deploy-on-host.sh`를 SSH로 호출한다.
Jenkins 컨테이너는 `/home/ubuntu/jenkins-data`를 `/var/jenkins_home`으로 bind mount하고,
Jenkins checkout 결과는 호스트의 `/home/ubuntu/jenkins-data/workspace/ssafy-a204-infra`에
실시간으로 공유된다. 별도의 파일 전송 단계는 없으며, 호스트 스크립트는 이 공유된 checkout을
사용하되 Compose와 인증서 볼륨은 호스트 경로에서 직접 해석한다.

Jenkins에는 `eyesonu-ec2-deploy-key`라는 SSH private key credential을 등록하고,
EC2의 `ubuntu` 계정이 해당 키를 허용해야 한다. Jenkinsfile의 `DEPLOY_HOST_ROOT`와
`DEPLOY_HOST_ENV_FILE`은 EC2 호스트의 실제 경로와 일치해야 한다.
Jenkins 에이전트의 `$HOME/.ssh/known_hosts`에는 배포 대상 호스트의 공개 키를 사전에 등록해야 하며,
파이프라인은 호스트 키 검증을 끄지 않고 등록된 키와 일치하는 경우에만 접속한다.

호스트에서 수동 배포가 필요하면 다음을 실행한다.

```bash
bash /home/ubuntu/jenkins-data/workspace/ssafy-a204-infra/infra/scripts/deploy-on-host.sh dev
bash /home/ubuntu/jenkins-data/workspace/ssafy-a204-infra/infra/scripts/deploy-on-host.sh master
```

Jenkins가 EC2와 다른 서버에서 실행된다면 `DEPLOY_SSH_HOST`, `DEPLOY_SSH_USER`,
`DEPLOY_HOST_ROOT`, `DEPLOY_HOST_ENV_FILE`을 실제 EC2 환경에 맞게 변경한다.

### Jenkins Docker socket access

Jenkins 컨테이너가 호스트 Docker Engine을 사용하려면 `/var/run/docker.sock`을 마운트하고,
호스트 소켓의 GID를 컨테이너 프로세스 그룹에 전달해야 한다.

```bash
docker run ... \
  -v /var/run/docker.sock:/var/run/docker.sock \
  --group-add "$(stat -c '%g' /var/run/docker.sock)" \
  ...
```

`--group-add`는 호스트마다 달라질 수 있는 Docker 소켓 GID를 실행 시점에 맞춘다.
Jenkins 이미지 내부의 고정된 `docker` 그룹만 사용하는 것보다 안전하다.

## 운영 주의사항

- `infra/.env.deploy`와 인증서 개인키는 Git에 올리지 않는다.
- AWS 보안 그룹에는 `80`, `443`, 제한된 관리자용 `22`만 허용한다.
- MySQL, RabbitMQ, MinIO, Docker API 포트는 외부에 열지 않는다.
- master 볼륨은 배포 전 백업 정책을 별도로 둔다.
- 현재 레거시 정리 스크립트는 컨테이너만 삭제하며 데이터 볼륨은 삭제하지 않는다.
