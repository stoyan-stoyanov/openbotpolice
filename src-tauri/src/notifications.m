#import <Foundation/Foundation.h>
#import <UserNotifications/UserNotifications.h>

// Owned for the life of the app. Callbacks copy their C strings before returning.
typedef void (*ClickCallback)(const char *);
typedef void (*ResultCallback)(void *, int);
// What the result callback gets, as notifications.rs reads it: for a permission question, macOS's
// UNAuthorizationStatus, or this when asking failed; for a notification, 0 if shown, else -1.
static const int SensorPermissionFailed = -1;
static ClickCallback clicked;
@interface SensorNotifications : NSObject <UNUserNotificationCenterDelegate>
@end
@implementation SensorNotifications
- (void)userNotificationCenter:(UNUserNotificationCenter *)center didReceiveNotificationResponse:(UNNotificationResponse *)response withCompletionHandler:(void (^)(void))completion {
    if (clicked && [response.actionIdentifier isEqualToString:UNNotificationDefaultActionIdentifier]) clicked(response.notification.request.identifier.UTF8String);
    completion();
}
// Shown while the app is in front too.
- (void)userNotificationCenter:(UNUserNotificationCenter *)center willPresentNotification:(UNNotification *)notification withCompletionHandler:(void (^)(UNNotificationPresentationOptions))completion {
    completion(UNNotificationPresentationOptionBanner | UNNotificationPresentationOptionList | UNNotificationPresentationOptionSound);
}
@end
static SensorNotifications *delegate;
// Only an app bundle has a notification center: outside one, as under `tauri dev`, asking raises.
bool sensor_notifications_init(ClickCallback callback) {
    NSBundle *bundle = NSBundle.mainBundle;
    if (!bundle.bundleIdentifier || ![bundle.bundlePath.pathExtension isEqualToString:@"app"]) return false;
    clicked = callback;
    delegate = [SensorNotifications new];
    [UNUserNotificationCenter currentNotificationCenter].delegate = delegate;
    return true;
}
void sensor_notifications_permission(bool request, void *context, ResultCallback callback) {
    UNUserNotificationCenter *center = [UNUserNotificationCenter currentNotificationCenter];
    if (request) {
        [center requestAuthorizationWithOptions:(UNAuthorizationOptionAlert | UNAuthorizationOptionSound) completionHandler:^(BOOL allowed, NSError *error) { callback(context, error ? SensorPermissionFailed : allowed ? UNAuthorizationStatusAuthorized : UNAuthorizationStatusDenied); }];
    } else {
        [center getNotificationSettingsWithCompletionHandler:^(UNNotificationSettings *settings) { callback(context, (int)settings.authorizationStatus); }];
    }
}
void sensor_notifications_send(const char *identifier, const char *title, const char *body, bool sound, void *context, ResultCallback callback) {
    UNMutableNotificationContent *content = [UNMutableNotificationContent new];
    content.title = [NSString stringWithUTF8String:title];
    content.body = [NSString stringWithUTF8String:body];
    if (sound) content.sound = UNNotificationSound.defaultSound;
    UNNotificationRequest *request = [UNNotificationRequest requestWithIdentifier:[NSString stringWithUTF8String:identifier] content:content trigger:nil];
    [[UNUserNotificationCenter currentNotificationCenter] addNotificationRequest:request withCompletionHandler:^(NSError *error) { callback(context, error ? -1 : 0); }];
}
