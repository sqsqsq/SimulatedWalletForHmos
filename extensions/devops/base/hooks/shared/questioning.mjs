/**
 * 蓝图独立质询与准入入口桥 —— 唯一派单由 `gates.mjs` (`story-cli review --prepare/--receive/--admit`)
 * 统一承担，本模块仅做兼容转发。
 */
export { prepareQuestioning, receiveQuestioning, admitAndPublishBlueprint } from '../../skills/story/scripts/core/gates.mjs';
