Pod::Spec.new do |s|
  s.name             = 'codec2_ffi'
  s.version          = '1.0.0'
  s.summary          = 'Codec2 speech codec for RavCom (Dart FFI).'
  s.description      = 'Codec2 by David Rowe (LGPL-2.1), speech codec only.'
  s.homepage         = 'https://github.com/drowe67/codec2'
  s.license          = { :file => '../src/codec2/COPYING' }
  s.author           = { 'RavCom' => 'noreply@example.invalid' }
  s.source           = { :path => '.' }
  # Classes/ holds one forwarder file per C source (CocoaPods cannot reference files outside the pod).
  s.source_files     = 'Classes/**/*'
  s.dependency 'Flutter'
  s.platform = :ios, '15.0'
  s.pod_target_xcconfig = {
    'DEFINES_MODULE' => 'YES',
    'EXCLUDED_ARCHS[sdk=iphonesimulator*]' => 'i386',
    'HEADER_SEARCH_PATHS' => '"${PODS_TARGET_SRCROOT}/../src" "${PODS_TARGET_SRCROOT}/../src/codec2"',
    'GCC_WARN_INHIBIT_ALL_WARNINGS' => 'YES',
  }
end
