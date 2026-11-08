import { AbilityConstant, UIAbility, Want } from '@kit.AbilityKit';
import { hilog } from '@kit.PerformanceAnalysisKit';
import { window } from '@kit.ArkUI';

const DOMAIN: number = 0x0000;

export default class EntryAbility extends UIAbility {
  onCreate(want: Want, launchParam: AbilityConstant.LaunchParam): void {
    hilog.info(DOMAIN, 'KYLIN_E2E', 'EntryAbility onCreate');
  }

  onDestroy(): void {
    hilog.info(DOMAIN, 'KYLIN_E2E', 'EntryAbility onDestroy');
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    windowStage.loadContent('pages/Index', (err) => {
      if (err.code) {
        hilog.error(DOMAIN, 'KYLIN_E2E', 'loadContent failed: %{public}s',
          JSON.stringify(err));
        return;
      }
      hilog.info(DOMAIN, 'KYLIN_E2E', 'loadContent succeeded');
    });
  }

  onWindowStageDestroy(): void {
    hilog.info(DOMAIN, 'KYLIN_E2E', 'onWindowStageDestroy');
  }

  onForeground(): void {
    hilog.info(DOMAIN, 'KYLIN_E2E', 'onForeground');
  }

  onBackground(): void {
    hilog.info(DOMAIN, 'KYLIN_E2E', 'onBackground');
  }
}
