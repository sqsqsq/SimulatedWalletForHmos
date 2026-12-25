/**
 * restore.js — 把一次归档覆盖前的备份写回系统正文。只写正文，附件和本地稿不动。
 * 写不写、覆盖的是不是用户确认过的那一版由通用层判断，这里与归档用同一套逐件发送和读回。
 */
'use strict';
const { capabilities, recoverOne, readRemoteScope, sendOperation } = require('./archive');

const restoreFromArchive = (reqNo, operation, options) => sendOperation(reqNo, 'restore', operation, options);

module.exports = { capabilities, readRemoteScope, recoverOne, restoreFromArchive };
