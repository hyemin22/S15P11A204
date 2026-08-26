# 외부 라이선스 및 에셋 고지

이 문서는 EyesOnU에서 직접 사용하는 외부 라이브러리, SDK, 이미지 에셋의 출처를 기록합니다. 각 라이브러리의 전이 의존성은 `package-lock.json`과 Maven 의존성 관리 파일을 기준으로 확인합니다.

## 외부 라이브러리 및 SDK

| 항목 | 사용 위치 | 출처 및 라이선스 확인 |
| --- | --- | --- |
| Vue / Vue Router / Pinia | 프론트엔드 | [vuejs.org](https://vuejs.org/), [github.com/vuejs/core](https://github.com/vuejs/core) / MIT |
| Vite | 프론트엔드 빌드 | [vite.dev](https://vite.dev/), [github.com/vitejs/vite](https://github.com/vitejs/vite) / MIT |
| Axios | HTTP 클라이언트 | [github.com/axios/axios](https://github.com/axios/axios) / MIT |
| Chart.js / vue-chartjs | 통계 차트 | [chartjs.org](https://www.chartjs.org/), [vue-chartjs.org](https://vue-chartjs.org/) / MIT |
| hls.js | HLS 영상 재생 | [github.com/video-dev/hls.js](https://github.com/video-dev/hls.js) / Apache-2.0 |
| lucide-vue-next | 아이콘 | [lucide.dev](https://lucide.dev/), [github.com/lucide-icons/lucide](https://github.com/lucide-icons/lucide) / ISC |
| browser-image-compression / heic-to | 이미지 처리 | 각 npm 패키지 저장소의 LICENSE / 버전별 라이선스 확인 |
| Spring Boot / Spring Security | 백엔드 | [spring.io/projects/spring-boot](https://spring.io/projects/spring-boot) / Apache-2.0 |
| MyBatis Spring Boot Starter | 백엔드 데이터 접근 | [github.com/mybatis/spring-boot-starter](https://github.com/mybatis/spring-boot-starter) / Apache-2.0 |
| MinIO Java SDK | 객체 저장소 연동 | [github.com/minio/minio-java](https://github.com/minio/minio-java) / Apache-2.0 |
| Kakao Maps JavaScript SDK | 지도 표시 | [Kakao Maps SDK 문서](https://developers.kakao.com/docs/latest/ko/local/dev-guide) / Kakao Developers 이용약관 및 정책 준수 |

## 이미지 및 mock 에셋

아래 파일은 GitHub 공개 전에 팀이 직접 제작했거나 사용 권한을 확보했는지 최종 확인해야 합니다. 외부 원본을 사용했다면 아래 표의 출처와 라이선스를 실제 정보로 교체합니다.

| 경로 | 확인 내용 |
| --- | --- |
| `apps/frontend/admin-dashboard/public/logo.png` | 팀 제작 또는 사용 허가 확인 필요 |
| `apps/frontend/admin-dashboard/public/cctv-marker.webp` | 팀 제작 또는 사용 허가 확인 필요 |
| `apps/frontend/admin-dashboard/public/mock/*` | mock 데이터 이미지의 제작자·사용 권한 확인 필요 |
| `apps/frontend/reporter-webapp/public/assets/eyesonu-logo.png` | 팀 제작 또는 사용 허가 확인 필요 |
| `apps/frontend/reporter-webapp/public/assets/kakao-map-preview.png` | 지도 화면 캡처·사용 권한 및 개인정보 포함 여부 확인 필요 |

## 소스코드 고지

외부 블로그, GitHub 저장소, Stack Overflow 등의 코드를 복사하거나 수정해 사용한 경우에는 해당 파일 또는 아래 목록에 원문 URL, 저작권자, 라이선스와 수정 여부를 추가합니다. 팀이 직접 작성한 코드는 별도의 외부 소스 고지 대상이 아닙니다.
