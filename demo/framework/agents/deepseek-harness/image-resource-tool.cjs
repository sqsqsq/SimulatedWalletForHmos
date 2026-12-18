'use strict';

const path = require('node:path');
const { createHash } = require('node:crypto');
const { pathToFileURL } = require('node:url');
const { createRequire } = require('node:module');

const IMAGE_RESOURCE_TOOL = 'crop_image';
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
const pngSignature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);

async function registerImageResourceTool(ctx, nativeRequire, scope, mayWriteResource) {
  const { defineTool, ToolArgsError } = await import(pathToFileURL(nativeRequire.resolve('@deepseek-ai/dsh-tools')).href);
  const attachmentRequire = createRequire(nativeRequire.resolve('@deepseek-ai/dsh-attachment-local'));
  const invalid = message => new ToolArgsError([message]);
  const coordinate = { type: 'integer', required: true };
  const dimensions = { width: coordinate, height: coordinate };

  ctx.tools.register(defineTool({
    name: IMAGE_RESOURCE_TOOL,
    description: 'Crop a signed user PNG or JPEG, optionally resize the crop, and save a PNG in the authorized product directory. Choose the region in original pixels as displayed after orientation. Read the source with read_image for its original dimensions.',
    parameters: {
      source_path: { type: 'string', required: true, description: 'The signed user image path.' },
      file_path: { type: 'string', required: true, description: 'A .png path within the current product write scope.' },
      replace_sha256: {
        type: 'string',
        description: 'To replace an existing PNG, provide its exact prior output SHA-256. Omit when creating a file.',
      },
      region: {
        type: 'object', required: true, additionalProperties: false,
        properties: { left: coordinate, top: coordinate, ...dimensions },
      },
      resize: {
        type: 'object', additionalProperties: false, properties: dimensions,
        description: 'Optional exact width and height of the output in pixels.',
      },
    },
    output: {
      schema: { type: 'object', additionalProperties: false, properties: {
        path: { type: 'string', required: true }, width: coordinate, height: coordinate,
        sha256: { type: 'string', required: true },
      } },
      render: (_args, value) => [{ type: 'text', text: JSON.stringify(value) }],
    },
    async execute(args, exec) {
      const reference = scope.signedImageReference(args.source_path);
      if (!reference) throw invalid('The image is outside the signed user material for this call.');
      if (path.extname(args.file_path).toLowerCase() !== '.png' || !mayWriteResource(args.file_path)) {
        throw invalid('Choose a .png path within the signed product write domain.');
      }
      const limits = ctx.get('attachments')?.imageLimits;
      if (!limits) throw invalid('Native image limits are unavailable.');
      const { region, resize, replace_sha256: replaceHash } = args;
      if (replaceHash !== undefined && (typeof replaceHash !== 'string' || !/^[a-f0-9]{64}$/u.test(replaceHash))) {
        throw invalid('Replacement requires the exact prior PNG SHA-256.');
      }
      if (![region.left, region.top, region.width, region.height, ...(resize ? [resize.width, resize.height] : [])]
        .every(Number.isSafeInteger) || region.left < 0 || region.top < 0 || region.width < 1 || region.height < 1
        || resize && (resize.width < 1 || resize.height < 1 || resize.width > limits.maxImageDimension
          || resize.height > limits.maxImageDimension || resize.width * resize.height > limits.maxImagePixels)) {
        throw invalid('The crop or output dimensions are invalid or outside native image limits.');
      }

      const { signal } = exec;
      const files = ctx.fs;
      let source;
      try {
        source = await files.resolve(reference.file, { signal });
      } catch (error) {
        if (error.code !== 'FS_NOT_FOUND') throw error;
        throw invalid('The signed image is missing, has changed, or no longer resolves within the approved scope.');
      }
      if (path.relative(reference.actual, files.processPath(source)) !== '') {
        throw invalid('The signed image no longer resolves to the approved file.');
      }
      const sourceInfo = await files.stat(source, signal);
      if (sourceInfo?.size > limits.maxImageBytes) throw invalid('The signed original exceeds the native input byte limit.');
      const bytes = await files.readBytes(source, signal, limits.maxImageBytes);
      if (sha256(bytes) !== reference.sha256) throw invalid('The signed image bytes have changed.');
      const target = await files.resolve(args.file_path, { signal });
      if (!mayWriteResource(files.processPath(target))) throw invalid('The resolved output is outside the product write domain.');
      const policy = ctx.sandboxPolicy.resolve({ session: exec.agent.session });
      if (policy.mode !== 'workspace-write') throw invalid('This call has no workspace image write permission.');

      const sharp = attachmentRequire('sharp');
      const existing = await files.stat(target, signal);
      let writeIntent = { kind: 'createIfAbsent' };
      if (existing) {
        if (existing.type !== 'file' || existing.size > limits.maxImageBytes) {
          throw invalid('Replacement requires an existing PNG within native image limits.');
        }
        const priorBytes = await files.readBytes(target, signal, limits.maxImageBytes);
        const observed = await files.stat(target, signal);
        if (observed?.version !== existing.version) throw invalid('The output changed while being read. Try again.');
        if (!Buffer.from(priorBytes).subarray(0, pngSignature.length).equals(pngSignature)) {
          throw invalid('The existing output is not a PNG.');
        }
        let priorMetadata;
        try { priorMetadata = await sharp(priorBytes, { failOn: 'error', limitInputPixels: limits.maxImagePixels }).metadata(); }
        catch { throw invalid('The existing output could not be identified as a PNG.'); }
        if (priorMetadata.format !== 'png' || !priorMetadata.width || !priorMetadata.height || priorMetadata.pages > 1) {
          throw invalid('Replacement requires an existing single-frame PNG.');
        }
        const currentHash = sha256(priorBytes);
        if (currentHash !== replaceHash) {
          throw invalid('The authorized PNG already exists. Its current SHA-256 is ' + currentHash +
            '. Supply this value as replace_sha256 to replace it.');
        }
        writeIntent = { kind: 'replaceIfVersion', version: existing.version };
      } else if (replaceHash) {
        throw invalid('The PNG to replace no longer exists.');
      }

      const input = sharp(bytes, { failOn: 'error', limitInputPixels: limits.maxImagePixels });
      let metadata;
      try { metadata = await input.metadata(); }
      catch { throw invalid('The signed image could not be decoded.'); }
      if (!['png', 'jpeg'].includes(metadata.format) || metadata.pages > 1) {
        throw invalid('The signed image must be a single-frame PNG or JPEG.');
      }
      const swap = metadata.orientation >= 5 && metadata.orientation <= 8;
      const width = swap ? metadata.height : metadata.width;
      const height = swap ? metadata.width : metadata.height;
      if (!width || !height || width > limits.maxImageDimension || height > limits.maxImageDimension
        || width * height > limits.maxImagePixels) throw invalid('The oriented original exceeds native image decode limits.');
      if (region.left + region.width > width || region.top + region.height > height) {
        throw invalid('The crop falls outside the oriented original image (' + width + 'x' + height + ' px).');
      }
      const cropped = input.autoOrient().extract(region);
      if (resize) cropped.resize(resize.width, resize.height, { fit: 'fill' });
      let output;
      try { output = await cropped.png().toBuffer({ resolveWithObject: true }); }
      catch { throw invalid('Native PNG encoding failed.'); }
      if (output.data.length > limits.maxImageBytes) throw invalid('The PNG exceeds native image limits.');

      if (!mayWriteResource(files.processPath(target))) throw invalid('The output location is no longer authorized.');
      const written = await files.writeBytes(target, output.data, writeIntent, signal, policy);
      ctx.emit('fs/observed', target, { kind: 'present', version: written.version }, exec);
      return { path: files.processPath(target), width: output.info.width, height: output.info.height, sha256: sha256(output.data) };
    },
  }));
}

module.exports = { IMAGE_RESOURCE_TOOL, registerImageResourceTool };
