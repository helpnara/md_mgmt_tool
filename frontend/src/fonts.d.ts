// 486 8번 — 글꼴 파일을 주소로 가져온다(인쇄 창에 같은 글꼴을 싣기 위해)
declare module "*.woff2?url" {
  const url: string;
  export default url;
}
