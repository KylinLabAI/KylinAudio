import { common } from '@kit.AbilityKit';
import { fileIo as fs } from '@kit.CoreFileKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { E2eRunner, E2eRun } from '../e2e/E2eCases';

// Host page for the case runner. It is headless-by-design for CI: the runner
// starts on first appear (no tap needed), writes the JSON-lines stream to
// files/<bundle>/files/e2e.jsonl, mirrors every line to hilog as `KYLIN_E2E <json>`
// for a `hdc hilog` pull, and shows the verdict.
@Entry
@Component
struct Index {
  @State status: string = 'running';
  @State summary: string = '';
  private started: boolean = false;

  aboutToAppear(): void {
    if (this.started) {
      return;
    }
    this.started = true;
    setTimeout(() => this.runAll(), 200);
  }

  private runAll(): void {
    const result: E2eRun = new E2eRunner().run();
    let payload = '';
    for (let i = 0; i < result.lines.length; i++) {
      payload += result.lines[i] + '\n';
      hilog.info(0x0000, 'KYLIN_E2E', '%{public}s', result.lines[i]);
    }
    const context = getContext(this) as common.UIAbilityContext;
    const path = context.filesDir + '/e2e.jsonl';
    try {
      const file = fs.openSync(path,
        fs.OpenMode.READ_WRITE | fs.OpenMode.CREATE | fs.OpenMode.TRUNC);
      fs.writeSync(file.fd, payload);
      fs.closeSync(file);
      hilog.info(0x0000, 'KYLIN_E2E', 'wrote %{public}s', path);
    } catch (error) {
      hilog.error(0x0000, 'KYLIN_E2E', 'log write failed: %{public}s',
        (error as Error).message);
    }
    this.status = result.ok ? 'E2E PASS' : 'E2E FAIL';
    this.summary = result.lines[result.lines.length - 1];
  }

  build() {
    Column({ space: 16 }) {
      Text('KylinAudio E2E')
        .fontSize(26)
        .fontWeight(FontWeight.Bold)
      Text(this.status)
        .fontSize(22)
        .fontColor(this.status === 'E2E FAIL' ? Color.Red : Color.Green)
      Text(this.summary)
        .fontSize(12)
        .fontColor(Color.Gray)
        .maxLines(4)
        .textAlign(TextAlign.Center)
      Button('Run again')
        .onClick(() => this.runAll())
    }
    .width('100%')
    .height('100%')
    .padding(24)
    .justifyContent(FlexAlign.Center)
  }
}
